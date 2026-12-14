"""Finite state machine for the device modes — pure logic, no hardware, no API.

Pattern after https://belderbos.dev/blog/build-finite-state-machine-python/:
    - TRANSITIONS maps each state to the set of states that may follow it
      (AUDIO_TRANSITIONS does the same for the audio substate)
    - StateMachine.transition() validates against the maps, records history
      and notifies subscribers (the post's "hooks")

Each mode is a class (Idle, AgriFr, AgriKb, Forum, Weather). An instance is an
immutable snapshot holding the selected item and the audio substate. Action
methods on a state return the next state (or `self` when nothing changes):

    input:  key_pressed(i), encoder_turned(i, delta), encoder_pressed(i)
    audio:  audio_loaded(), audio_playing(progress), audio_ended(), load_failed()

Audio substate per mode:
    LOADING ──audio_loaded──▶ READY ──audio_playing──▶ PLAYING ──audio_ended──▶ ENDED
                                                          ▲ │ right press
                                                          │ ▼
                                                        PAUSED
    LOADING ──load_failed──▶ ERROR   (API unreachable; list or audio could not be fetched)
    Selecting another item or pressing the left encoder goes back to LOADING;
    pressing the mode button again refetches the list.

Subscribers get a StateChange(action, previous, current) after every change and
do all the side effects (fetching, playback, LEDs).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from enum import StrEnum, auto
from typing import Callable, ClassVar

from config import ENC_SCROLL, ENC_VOLUME, VOLUME_DEFAULT, VOLUME_STEP


class InvalidTransition(Exception):
    pass


# --- audio substate ---------------------------------------------------------


class AudioStatus(StrEnum):
    LOADING = auto()  # waiting for the audio of the selected item
    READY = auto()  # audio is available; start playing from the beginning
    PLAYING = auto()
    PAUSED = auto()
    ENDED = auto()  # played to the end, or there was nothing to play
    ERROR = auto()  # fetching the list or the audio failed


AUDIO_TRANSITIONS: dict[AudioStatus, set[AudioStatus]] = {
    AudioStatus.LOADING: {AudioStatus.LOADING, AudioStatus.READY, AudioStatus.ENDED, AudioStatus.ERROR},
    AudioStatus.READY: {AudioStatus.LOADING, AudioStatus.PLAYING},
    AudioStatus.PLAYING: {AudioStatus.LOADING, AudioStatus.PLAYING, AudioStatus.PAUSED, AudioStatus.ENDED},
    AudioStatus.PAUSED: {AudioStatus.LOADING, AudioStatus.PLAYING},
    AudioStatus.ENDED: {AudioStatus.LOADING},
    AudioStatus.ERROR: {AudioStatus.LOADING},
}


@dataclass(frozen=True)
class Audio:
    status: AudioStatus = AudioStatus.LOADING
    progress: float = 0.0  # 0..1


# --- mode states --------------------------------------------------------------


@dataclass(frozen=True)
class State:
    name: ClassVar[str]
    selected: int = 0
    audio: Audio = field(default_factory=Audio)

    def item_count(self, sm: StateMachine) -> int:
        return 0

    # input actions

    def key_pressed(self, sm: StateMachine, i: int) -> State:
        # enter (or re-enter to refresh) the button's mode at its first item
        return MODES[i]()

    def encoder_turned(self, sm: StateMachine, i: int, delta: int) -> State:
        if i != ENC_SCROLL:
            return self
        n = self.item_count(sm)
        # no wrap around: the knob stops at the first and the last item
        selected = max(0, min(n - 1, self.selected + delta)) if n else 0
        if selected == self.selected:
            return self
        return replace(self, selected=selected, audio=Audio(AudioStatus.LOADING))

    def encoder_pressed(self, sm: StateMachine, i: int) -> State:
        status = self.audio.status
        if i == ENC_SCROLL:
            # play / pause
            if status is AudioStatus.PLAYING:
                return replace(self, audio=replace(self.audio, status=AudioStatus.PAUSED))
            if status is AudioStatus.PAUSED:
                return replace(self, audio=replace(self.audio, status=AudioStatus.PLAYING))
        elif i == ENC_VOLUME:
            # restart the selected item
            if self.item_count(sm) and status is not AudioStatus.LOADING:
                return replace(self, audio=Audio(AudioStatus.LOADING))
        return self

    # audio actions

    def audio_loaded(self, sm: StateMachine) -> State:
        if self.audio.status is AudioStatus.LOADING:
            return replace(self, audio=Audio(AudioStatus.READY))
        return self

    def audio_playing(self, sm: StateMachine, progress: float) -> State:
        if self.audio.status in (AudioStatus.READY, AudioStatus.PLAYING) and progress != self.audio.progress:
            return replace(self, audio=Audio(AudioStatus.PLAYING, max(0.0, min(1.0, progress))))
        return self

    def audio_ended(self, sm: StateMachine) -> State:
        if self.audio.status is AudioStatus.PLAYING:
            return replace(self, audio=Audio(AudioStatus.ENDED, 1.0))
        if self.audio.status is AudioStatus.LOADING:  # nothing to play
            return replace(self, audio=Audio(AudioStatus.ENDED, 0.0))
        return self

    def load_failed(self, sm: StateMachine) -> State:
        if self.audio.status is AudioStatus.LOADING:
            return replace(self, audio=Audio(AudioStatus.ERROR))
        return self


@dataclass(frozen=True)
class Idle(State):
    """After boot, before any mode button was pressed."""

    name: ClassVar[str] = "idle"
    audio: Audio = field(default_factory=lambda: Audio(AudioStatus.ENDED))


class AgriFr(State):
    name: ClassVar[str] = "agri_fr"

    def item_count(self, sm: StateMachine) -> int:
        return sm.agri_count


class AgriKb(State):
    name: ClassVar[str] = "agri_kb"

    def item_count(self, sm: StateMachine) -> int:
        return sm.agri_count


class Forum(State):
    name: ClassVar[str] = "forum"

    def item_count(self, sm: StateMachine) -> int:
        return sm.forum_count


class Weather(State):
    name: ClassVar[str] = "weather"

    def item_count(self, sm: StateMachine) -> int:
        return 1


MODES: list[type[State]] = [AgriFr, AgriKb, Forum, Weather]  # index = button

TRANSITIONS: dict[type[State], set[type[State]]] = {
    Idle: set(MODES),
    AgriFr: set(MODES),
    AgriKb: set(MODES),
    Forum: set(MODES),
    Weather: set(MODES),
}


# --- machine --------------------------------------------------------------------


@dataclass(frozen=True)
class StateChange:
    action: str  # "key_pressed", "encoder_turned", "volume", "audio_loaded", "agri_count", …
    previous: State
    current: State


Subscriber = Callable[[StateChange], None]


class StateMachine:
    def __init__(self, initial: State | None = None, transitions=TRANSITIONS, history_len: int = 100) -> None:
        self._state = initial or Idle()
        self._transitions = transitions
        self._history: deque[tuple[State, State]] = deque(maxlen=history_len)
        self._subscribers: list[Subscriber] = []
        self._agri_count = 0
        self._forum_count = 0
        self._volume = VOLUME_DEFAULT

    @property
    def current(self) -> State:
        return self._state

    @property
    def history(self) -> list[tuple[State, State]]:
        return list(self._history)

    @property
    def volume(self) -> int:
        return self._volume

    @property
    def agri_count(self) -> int:
        return self._agri_count

    @agri_count.setter
    def agri_count(self, n: int) -> None:
        self._agri_count = n
        self._count_changed("agri_count", (AgriFr, AgriKb))

    @property
    def forum_count(self) -> int:
        return self._forum_count

    @forum_count.setter
    def forum_count(self, n: int) -> None:
        self._forum_count = n
        self._count_changed("forum_count", (Forum,))

    def subscribe(self, subscriber: Subscriber) -> Callable[[], None]:
        self._subscribers.append(subscriber)
        return lambda: self._subscribers.remove(subscriber)

    # --- actions --------------------------------------------------------------

    def key_pressed(self, i: int) -> None:
        self._apply("key_pressed", self._state.key_pressed(self, i))

    def encoder_turned(self, i: int, delta: int) -> None:
        if i == ENC_VOLUME:
            volume = max(0, min(100, self._volume + delta * VOLUME_STEP))
            if volume != self._volume:
                self._volume = volume
                self._notify(StateChange("volume", self._state, self._state))
            return
        self._apply("encoder_turned", self._state.encoder_turned(self, i, delta))

    def encoder_pressed(self, i: int) -> None:
        self._apply("encoder_pressed", self._state.encoder_pressed(self, i))

    def audio_loaded(self) -> None:
        self._apply("audio_loaded", self._state.audio_loaded(self))

    def audio_playing(self, progress: float) -> None:
        self._apply("audio_playing", self._state.audio_playing(self, progress))

    def audio_ended(self) -> None:
        self._apply("audio_ended", self._state.audio_ended(self))

    def load_failed(self) -> None:
        self._apply("load_failed", self._state.load_failed(self))

    # --- transitions ----------------------------------------------------------

    def can_transition(self, to: State) -> bool:
        cur = self._state
        if type(to) not in self._transitions.get(type(cur), set()):
            return False
        # Within the same mode the audio substate has to follow its own map;
        # entering a mode always starts fresh.
        if type(to) is type(cur) and to.audio.status is not cur.audio.status:
            return to.audio.status in AUDIO_TRANSITIONS[cur.audio.status]
        return True

    def transition(self, to: State, action: str = "transition") -> None:
        if not self.can_transition(to):
            raise InvalidTransition(f"{action}: cannot go from {self._state} to {to}")
        previous = self._state
        self._state = to
        self._history.append((previous, to))
        self._notify(StateChange(action, previous, to))

    def _apply(self, action: str, to: State) -> None:
        if to is not self._state:
            self.transition(to, action)

    def _count_changed(self, action: str, modes: tuple[type[State], ...]) -> None:
        cur = self._state
        if not isinstance(cur, modes):
            self._notify(StateChange(action, cur, cur))
            return
        n = cur.item_count(self)
        if cur.selected >= max(n, 1):
            # list shrank below the selection: jump to the last item
            self.transition(replace(cur, selected=max(n - 1, 0), audio=Audio(AudioStatus.LOADING)), action)
        else:
            self._notify(StateChange(action, cur, cur))

    def _notify(self, change: StateChange) -> None:
        for subscriber in list(self._subscribers):
            subscriber(change)
