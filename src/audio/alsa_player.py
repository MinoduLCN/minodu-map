"""Audio playback on the Raspberry Pi through ALSA (ReSpeaker 2-Mic HAT).

Pipeline per track, on a background thread:
    mp3 (backend)  ──mpg123──▶ raw PCM ─┐
    wav (TTS)      ──wave───▶ raw PCM ─┴─▶ paced writes ──▶ aplay -D AUDIO_DEVICE

The writer only stays AUDIO_LEAD_S ahead of real time, so pausing (= stop
writing) takes effect almost immediately and progress follows what is audible.
Volume is set on the sound card's mixer with amixer, so it costs no CPU.

Needs: aplay + amixer (alsa-utils, preinstalled) and mpg123 (`sudo apt install mpg123`).
"""

from __future__ import annotations

import io
import os
import subprocess
import threading
import time
import wave
from typing import Callable

from audio.player import Player
from config import AUDIO_DEVICE, AUDIO_LEAD_S, AUDIO_MIXER_CARD, AUDIO_MIXER_CONTROL

MP3_RATE = 44100
MP3_CHANNELS = 2
SAMPLE_BYTES = 2  # S16_LE


class AlsaPlayer(Player):
    # Command names as attributes so they can be swapped out in tests.
    aplay = "aplay"
    amixer = "amixer"
    mpg123 = "mpg123"

    def __init__(self, log: Callable[[str], None] = print) -> None:
        self._log = log
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._procs: set[subprocess.Popen] = set()  # mpg123 / aplay of the current track

        # progress clock; only touched under _lock
        self._length = 0.0
        self._started_at: float | None = None  # shifted forward by pauses
        self._paused_at: float | None = None
        self._finished = False

    # --- Player -----------------------------------------------------------------

    def play(self, data: bytes) -> None:
        self.stop()
        self._stop = threading.Event()
        self._resume.set()
        with self._lock:
            self._started_at = self._paused_at = None
            self._finished = False
        self._thread = threading.Thread(target=self._run, args=(data, self._stop), name="alsa-player", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        with self._lock:
            if self._started_at is not None and self._paused_at is None:
                self._paused_at = time.monotonic()
                self._resume.clear()

    def resume(self) -> None:
        with self._lock:
            if self._paused_at is not None and self._started_at is not None:
                self._started_at += time.monotonic() - self._paused_at
                self._paused_at = None
                self._resume.set()

    def stop(self) -> None:
        # Never blocks: the main loop calls this on every scroll. The old thread
        # notices the stop event (its processes are killed) and exits on its own.
        self._stop.set()
        self._resume.set()  # wake a paused writer so it can exit
        self._thread = None
        with self._lock:
            self._started_at = self._paused_at = None
            for proc in self._procs:
                proc.kill()
            self._procs.clear()

    def set_volume(self, volume: int) -> None:
        # -M: perceptual ("mapped") volume scale instead of raw register values
        cmd = [self.amixer, "-q", "-M", "-c", AUDIO_MIXER_CARD, "sset", AUDIO_MIXER_CONTROL, f"{volume}%"]
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            self._log(f"♪ amixer failed: {e}")

    def progress(self) -> float | None:
        with self._lock:
            if self._started_at is None:
                return None
            now = self._paused_at or time.monotonic()
            return min(max((now - self._started_at) / self._length, 0.0), 1.0)

    def finished(self) -> bool:
        with self._lock:
            done, self._finished = self._finished, False
            return done

    # --- playback thread ----------------------------------------------------------

    def _run(self, data: bytes, stop: threading.Event) -> None:
        try:
            pcm, rate, channels = self._decode(data, stop)
        except Exception as e:
            self._log(f"♪ cannot decode audio: {e}")
            self._end(stop)
            return
        if stop.is_set():
            return

        frame = SAMPLE_BYTES * channels
        bytes_per_s = rate * frame
        chunk = (bytes_per_s // 20) // frame * frame  # 50 ms
        lead = int(AUDIO_LEAD_S * bytes_per_s)

        cmd = [self.aplay, "-q", "-D", AUDIO_DEVICE, "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", str(channels)]
        try:
            proc = self._spawn(cmd, stop, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            self._log(f"♪ aplay failed: {e}")
            self._end(stop)
            return
        if proc is None:
            return

        with self._lock:
            if stop.is_set():  # stopped while aplay started; don't touch the next track's clock
                proc.kill()
                return
            self._length = max(len(pcm) / bytes_per_s, 0.001)
            self._started_at = time.monotonic()
        self._log(f"♪ play {self._length:.0f}s on {AUDIO_DEVICE}")

        written = 0
        try:
            while written < len(pcm) and not stop.is_set():
                self._resume.wait()
                with self._lock:
                    if self._started_at is None:
                        break
                    elapsed = time.monotonic() - self._started_at
                if written > elapsed * bytes_per_s + lead:
                    time.sleep(0.01)  # far enough ahead of the speaker
                    continue
                proc.stdin.write(pcm[written : written + chunk])
                proc.stdin.flush()
                written += chunk
        except OSError as e:  # BrokenPipeError when aplay died, …
            self._log(f"♪ aplay exited early: {e}")
        finally:
            if stop.is_set():
                proc.kill()
            else:
                try:
                    proc.stdin.close()  # aplay drains its buffer, then exits
                except OSError:
                    pass
            proc.wait()
            with self._lock:
                self._procs.discard(proc)

        self._end(stop)

    def _spawn(self, cmd: list[str], stop: threading.Event, **kw) -> subprocess.Popen | None:
        """Start a process that stop() can kill; None when already stopped."""
        with self._lock:
            if stop.is_set():
                return None
            proc = subprocess.Popen(cmd, **kw)
            self._procs.add(proc)
            return proc

    def _end(self, stop: threading.Event) -> None:
        if stop.is_set():
            return  # stopped on purpose, not a natural end
        with self._lock:
            self._started_at = self._paused_at = None
            self._finished = True

    def _decode(self, data: bytes, stop: threading.Event) -> tuple[bytes, int, int]:
        """→ (S16_LE pcm, sample rate, channels)"""
        if data[:4] == b"RIFF":
            with wave.open(io.BytesIO(data)) as w:
                if w.getsampwidth() != SAMPLE_BYTES:
                    raise ValueError(f"unsupported wav sample width {w.getsampwidth()}")
                return w.readframes(w.getnframes()), w.getframerate(), w.getnchannels()
        # mp3: let mpg123 decode to fixed-format raw PCM on stdout
        # niced, so decoding a long file can't starve the main loop on a slow Pi
        cmd = [self.mpg123, "-q", "-s", "-e", "s16", "-r", str(MP3_RATE), "--stereo", "-"]
        proc = self._spawn(
            cmd, stop, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=lambda: os.nice(10)
        )
        if proc is None:
            return b"", MP3_RATE, MP3_CHANNELS
        out, err = proc.communicate(data)
        with self._lock:
            self._procs.discard(proc)
        if proc.returncode and not stop.is_set():
            raise RuntimeError(f"mpg123 exited with {proc.returncode}: {err.decode(errors='replace').strip()}")
        return out, MP3_RATE, MP3_CHANNELS
