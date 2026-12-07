"""Audio playback for the emulator via pygame.mixer.

Decodes the whole file (mp3 from the backend, wav from TTS) into a Sound so
its length is known up front; progress is elapsed play time / length.
"""

from __future__ import annotations

import io
import time
from typing import Callable

import pygame

from audio.player import Player


class PygamePlayer(Player):
    def __init__(self, log: Callable[[str], None] = print) -> None:
        self._log = log
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        self._volume = 1.0
        self._sound: pygame.mixer.Sound | None = None
        self._channel: pygame.mixer.Channel | None = None
        self._length = 0.0
        self._started_at = 0.0  # shifted forward by pauses
        self._paused_at: float | None = None
        self._finished = False

    def play(self, data: bytes) -> None:
        self.stop()
        try:
            self._sound = pygame.mixer.Sound(file=io.BytesIO(data))
        except pygame.error as e:
            self._log(f"♪ cannot decode audio: {e}")
            self._finished = True  # reported as ended
            return
        self._length = max(self._sound.get_length(), 0.001)
        self._channel = self._sound.play()
        self._channel.set_volume(self._volume)
        self._started_at = time.monotonic()
        self._paused_at = None
        self._finished = False
        self._log(f"♪ play {self._length:.0f}s")

    def pause(self) -> None:
        if self._channel and self._paused_at is None:
            self._channel.pause()
            self._paused_at = time.monotonic()

    def resume(self) -> None:
        if self._channel and self._paused_at is not None:
            self._channel.unpause()
            self._started_at += time.monotonic() - self._paused_at
            self._paused_at = None

    def stop(self) -> None:
        if self._channel:
            self._channel.stop()
        self._sound = self._channel = None
        self._paused_at = None

    def set_volume(self, volume: int) -> None:
        self._volume = volume / 100
        if self._channel:
            self._channel.set_volume(self._volume)

    def progress(self) -> float | None:
        if not self._channel:
            return None
        # a paused channel still counts as busy, so only check for the end while playing
        if self._paused_at is None and not self._channel.get_busy():
            self.stop()
            self._finished = True
            return None
        now = self._paused_at or time.monotonic()
        return min((now - self._started_at) / self._length, 1.0)

    def finished(self) -> bool:
        self.progress()  # advance
        done, self._finished = self._finished, False
        return done
