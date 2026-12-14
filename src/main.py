"""minodu-map entry point — shared app logic for the emulator and the real device.

The app only talks to the `Board` interface (hal/base.py). Which implementation
is used is picked at startup:
    --hw emulator   pygame window (hal/emulator/)
    --hw pi         real hardware on the Raspberry Pi (hal/pi/)
Without --hw, the MINODU_HW env var is used; otherwise it auto-detects a
Raspberry Pi and falls back to the emulator.

The data source is the live Minodu API (--api-url, default API_BASE_URL) or,
with --api fake (or MINODU_API=fake), built-in sample data with generated
tones for working offline. If the API can't be reached, the strip shows a red
error wave; press the mode button again to retry.

Audio follows the board (ALSA on the Pi, pygame in the emulator) unless
--player simulated (or MINODU_PLAYER=simulated) is given: then nothing is
played and each item just "plays" silently for SIMULATED_PLAY_S — handy for
debugging the state flow without sound.

Data flow:
    board input edges ──▶ StateMachine actions (key_pressed, encoder_turned, encoder_pressed)
    StateMachine ──StateChange──▶ Device.on_change: fetch lists / audio, drive the player, LEDs
    background fetches + player ──▶ StateMachine actions (counts, audio_loaded/playing/ended)

The state machine (app/state.py) knows nothing about hardware or the API;
everything with side effects lives in Device below.

Run from the repo root:
    uv run python src/main.py               # auto-detect
    uv run python src/main.py --hw emulator
    uv run python src/main.py --hw pi
    uv run python src/main.py --player simulated
    uv run python src/main.py --api fake
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor

from api import Item, MinoduClient, load_audio, load_items
from app.display import is_animated, render
from app.state import AgriFr, AgriKb, AudioStatus, Forum, Idle, State, StateChange, StateMachine
from audio.player import Player, SimulatedPlayer
from config import (
    API_BASE_URL,
    AUTOPLAY_DELAY_S,
    ENC_SCROLL,
    NUM_BUTTONS,
    NUM_ENCODERS,
    SCROLL_LOCK_S,
    STALL_S,
    TICK_S,
    VOLUME_OVERLAY_S,
)
from hal.base import Board

HW_CHOICES = ("emulator", "pi")
PLAYER_CHOICES = ("auto", "simulated")
API_CHOICES = ("live", "fake")

ItemKey = tuple[str, int]  # (mode name, selected index)


def is_raspberry_pi() -> bool:
    try:
        with open("/proc/device-tree/model") as f:
            return "Raspberry Pi" in f.read()
    except OSError:
        return False


def make_board(hw: str) -> Board:
    # Import lazily so the Pi doesn't need pygame and the Mac doesn't need blinka.
    if hw == "pi":
        from hal.pi import PiBoard

        return PiBoard()
    from hal.emulator import EmulatorBoard

    return EmulatorBoard()


def make_player(hw: str, kind: str) -> Player:
    if kind == "simulated":
        return SimulatedPlayer(log)
    if hw == "pi":
        from audio.alsa_player import AlsaPlayer

        return AlsaPlayer(log)
    from audio.pygame_player import PygamePlayer

    return PygamePlayer(log)


def make_client(kind: str, url: str) -> MinoduClient:
    if kind == "fake":
        from api.fake import FakeClient

        return FakeClient()
    return MinoduClient(url)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def key_of(state: State) -> ItemKey:
    return state.name, state.selected


class Device:
    """Subscribes to the state machine and performs every side effect.

    Network calls run on a thread pool; their results are fed back into the
    state machine from tick() on the main thread, so the machine and its
    subscribers only ever run on one thread.
    """

    def __init__(self, board: Board, sm: StateMachine, client: MinoduClient, player: Player) -> None:
        self.board = board
        self.sm = sm
        self.client = client
        self.player = player
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fetch")  # room for abandoned requests

        self._items: dict[str, list[Item]] = {}  # last loaded list per mode
        self._list_job: tuple[str, Future] | None = None
        self._audio_due: tuple[ItemKey, float] | None = None  # debounced audio request
        self._audio_job: tuple[ItemKey, Future] | None = None
        self._audio_cache: tuple[ItemKey, bytes] | None = None  # for restart without refetch
        self._lock_until = 0.0  # scroll lock end for the request in flight

        if type(sm._state) != Idle:
            self._start_list_job(sm._state.name)

        self._volume_changed_at = -1e9
        self._volume_overlay = False  # overlay currently on the strip
        self._dirty = True

        sm.subscribe(self.on_change)
        player.set_volume(sm.volume)

    # --- state changes → side effects -----------------------------------------

    def on_change(self, change: StateChange) -> None:
        prev, cur = change.previous, change.current
        if change.action != "audio_playing":
            log(f"{change.action}: {_describe(cur)}")
        self._dirty = True

        if change.action == "volume":
            self._volume_changed_at = time.monotonic()
            self._volume_overlay = True
            self.player.set_volume(self.sm.volume)
            return

        if change.action == "key_pressed":
            # (re-)entering a mode: refresh its list, then load the first item
            self.player.stop()
            self._audio_due = None
            self._audio_cache = None
            self._start_list_job(cur.name)
            return

        status, prev_status = cur.audio.status, prev.audio.status
        if status is AudioStatus.LOADING and (status is not prev_status or cur.selected != prev.selected):
            self.player.stop()
            self._cancel_audio_job()
            # restart (encoder press) loads right away; scrolling waits for the knob to settle
            delay = 0.0 if change.action == "encoder_pressed" else AUTOPLAY_DELAY_S
            self._audio_due = (key_of(cur), time.monotonic() + delay)
        elif status is AudioStatus.READY and prev_status is not AudioStatus.READY:
            self.player.play(self._audio_cache[1])
        elif status is AudioStatus.PAUSED and prev_status is AudioStatus.PLAYING:
            self.player.pause()
        elif status is AudioStatus.PLAYING and prev_status is AudioStatus.PAUSED:
            self.player.resume()

    @property
    def busy(self) -> bool:
        """True during the first SCROLL_LOCK_S of fetching the list or the selected item's audio.

        After that the knob scrolls again; moving on cancels the request.
        """
        in_flight = self._list_job is not None or self._audio_job is not None
        return in_flight and time.monotonic() < self._lock_until

    def _start_list_job(self, mode: str) -> None:
        self._list_job = (mode, self._pool.submit(load_items, self.client, mode))
        self._lock_until = time.monotonic() + SCROLL_LOCK_S

    def _cancel_audio_job(self) -> None:
        """Forget the audio request in flight. A running HTTP call can't be interrupted,
        so it finishes in the background and its result is dropped."""
        if self._audio_job:
            self._audio_job[1].cancel()
            self._audio_job = None

    # --- per tick: feed results back into the state machine --------------------

    def tick(self, now: float) -> None:
        self._check_list_job(now)
        self._check_audio_due(now)
        self._check_audio_job()
        self._check_player()

        if self._volume_overlay and now - self._volume_changed_at >= VOLUME_OVERLAY_S:
            self._volume_overlay = False
            self._dirty = True  # overlay timed out: redraw the mode view
        if self._dirty or is_animated(self.sm, now, self._volume_changed_at):
            render(self.sm, self.board.pixels, now, self._volume_changed_at)
            self._dirty = False
        self.board.show()

    def _check_list_job(self, now: float) -> None:
        if not (self._list_job and self._list_job[1].done()):
            return
        mode, fut = self._list_job
        self._list_job = None
        try:
            items = fut.result()
            failed = False
        except Exception as e:
            log(f"loading {mode} failed: {e}")
            items, failed = [], True
        self._items[mode] = items

        cur = self.sm.current
        if isinstance(cur, (AgriFr, AgriKb)):
            self.sm.agri_count = len(items)
        elif isinstance(cur, Forum):
            self.sm.forum_count = len(items)

        cur = self.sm.current
        if cur.name != mode or cur.audio.status is not AudioStatus.LOADING:
            return
        if failed:
            self.sm.load_failed()
        elif items:
            self._audio_due = (key_of(cur), now)
        else:
            self.sm.audio_ended()  # nothing to play

    def _check_audio_due(self, now: float) -> None:
        if not self._audio_due or now < self._audio_due[1]:
            return
        key, _ = self._audio_due
        self._audio_due = None
        cur = self.sm.current
        if key != key_of(cur) or cur.audio.status is not AudioStatus.LOADING:
            return  # selection moved on
        if self._audio_cache and self._audio_cache[0] == key:
            self.sm.audio_loaded()
            return
        items = self._items.get(cur.name, [])
        if cur.selected >= len(items):
            return  # list not loaded yet; _check_list_job will request again
        self._audio_job = (key, self._pool.submit(load_audio, self.client, items[cur.selected]))
        self._lock_until = now + SCROLL_LOCK_S

    def _check_audio_job(self) -> None:
        if not (self._audio_job and self._audio_job[1].done()):
            return
        key, fut = self._audio_job
        self._audio_job = None
        cur = self.sm.current
        if key != key_of(cur) or cur.audio.status is not AudioStatus.LOADING:
            return  # stale
        try:
            data = fut.result()
        except Exception as e:
            log(f"loading audio failed: {e}")
            self.sm.load_failed()
            return
        self._audio_cache = (key, data)
        self.sm.audio_loaded()

    def _check_player(self) -> None:
        if self.player.finished():
            self.sm.audio_ended()
            return
        progress = self.player.progress()
        if progress is not None:
            self.sm.audio_playing(progress)

    def shutdown(self) -> None:
        self.player.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)


def _describe(state: State) -> str:
    if isinstance(state, Idle):
        return "idle"
    return f"{state.name} #{state.selected + 1} audio={state.audio.status} {state.audio.progress:.0%}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--hw",
        choices=HW_CHOICES,
        default=os.environ.get("MINODU_HW") or ("pi" if is_raspberry_pi() else "emulator"),
        help="board implementation to run on (default: $MINODU_HW or auto-detect)",
    )
    parser.add_argument(
        "--player",
        choices=PLAYER_CHOICES,
        default=os.environ.get("MINODU_PLAYER") or "auto",
        help="auto: real audio for the board; simulated: silent fake playback (default: $MINODU_PLAYER or auto)",
    )
    parser.add_argument(
        "--api",
        choices=API_CHOICES,
        default=os.environ.get("MINODU_API") or "live",
        help="live: the Minodu API; fake: offline sample data (default: $MINODU_API or live)",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("MINODU_API_URL") or API_BASE_URL,
        help=f"base URL of the live API (default: $MINODU_API_URL or {API_BASE_URL})",
    )
    args = parser.parse_args()

    board = make_board(args.hw)
    try:
        run(board, make_player(args.hw, args.player), make_client(args.api, args.api_url))
    except KeyboardInterrupt:
        pass
    finally:
        board.shutdown()
    print("bye", flush=True)
    return 0


def run(board: Board, player: Player, client: MinoduClient) -> None:
    sm = StateMachine(initial=AgriFr())
    device = Device(board, sm, client, player)

    # edge-tracking state
    prev_buttons = [False] * NUM_BUTTONS
    prev_enc_pos = [board.encoder_position(i) for i in range(NUM_ENCODERS)]
    prev_enc_btn = [False] * NUM_ENCODERS

    log(f"running on {type(board).__name__} — press a mode button")

    next_tick = time.monotonic()
    last_poll = next_tick
    try:
        while board.running:
            board.poll()
            now = time.monotonic()
            stalled = now - last_poll > STALL_S
            if stalled:
                log(f"main loop stalled for {now - last_poll:.2f}s")
            last_poll = now

            for i in range(NUM_BUTTONS):
                if board.buttons[i] and not prev_buttons[i]:
                    sm.key_pressed(i)
                prev_buttons[i] = board.buttons[i]

            for i in range(NUM_ENCODERS):
                pos = board.encoder_position(i)
                if pos != prev_enc_pos[i]:
                    # scrolling while a fetch is in flight or the loop was stuck is dropped, not queued
                    if not (i == ENC_SCROLL and (device.busy or stalled)):
                        sm.encoder_turned(i, pos - prev_enc_pos[i])
                    prev_enc_pos[i] = pos

                if board.encoder_buttons[i] and not prev_enc_btn[i]:
                    sm.encoder_pressed(i)
                prev_enc_btn[i] = board.encoder_buttons[i]

            device.tick(time.monotonic())

            next_tick += TICK_S
            time.sleep(max(0.0, next_tick - time.monotonic()))
            next_tick = max(next_tick, time.monotonic() - TICK_S)
    finally:
        device.shutdown()


if __name__ == "__main__":
    sys.exit(main())
