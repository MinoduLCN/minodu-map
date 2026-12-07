"""Audio playback interface.

Real backends (aplay on the Pi, pygame.mixer on the Mac) come with the audio
milestone; until then SimulatedPlayer pretends to play for a fixed duration so
the PLAYING / ENDED states can be exercised end to end.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Callable

from config import SIMULATED_PLAY_S


class Player(ABC):
    @abstractmethod
    def play(self, data: bytes) -> None:
        """Stop whatever is playing and start `data` (mp3 or wav) from the beginning."""

    @abstractmethod
    def pause(self) -> None: ...

    @abstractmethod
    def resume(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def set_volume(self, volume: int) -> None:
        """volume: 0..100"""

    @abstractmethod
    def progress(self) -> float | None:
        """Playback position 0..1 while playing, None when nothing is playing."""

    @abstractmethod
    def finished(self) -> bool:
        """True once after playback ran to the end."""


class SimulatedPlayer(Player):
    def __init__(self, log: Callable[[str], None] = print, duration: float = SIMULATED_PLAY_S) -> None:
        self._log = log
        self._duration = duration
        self._started_at: float | None = None  # shifted forward by pauses
        self._paused_at: float | None = None
        self._finished = False

    def play(self, data: bytes) -> None:
        self._log(f"♪ play {len(data)} bytes (simulated {self._duration:g}s)")
        self._started_at = time.monotonic()
        self._paused_at = None
        self._finished = False

    def pause(self) -> None:
        if self._started_at is not None and self._paused_at is None:
            self._paused_at = time.monotonic()
            self._log("♪ pause")

    def resume(self) -> None:
        if self._paused_at is not None:
            self._started_at += time.monotonic() - self._paused_at
            self._paused_at = None
            self._log("♪ resume")

    def stop(self) -> None:
        if self._started_at is not None:
            self._log("♪ stop")
        self._started_at = self._paused_at = None

    def set_volume(self, volume: int) -> None:
        self._log(f"♪ volume {volume}")

    def progress(self) -> float | None:
        if self._started_at is None:
            return None
        now = self._paused_at or time.monotonic()
        p = (now - self._started_at) / self._duration
        if p >= 1.0:
            self._started_at = None
            self._finished = True
            return None
        return p

    def finished(self) -> bool:
        self.progress()  # advance
        done, self._finished = self._finished, False
        return done
