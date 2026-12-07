"""Real-hardware Board for the Raspberry Pi.

Wiring (ported from hardware/tests/keys_strip_encoder_sound.py):
    GPIO10 (SPI MOSI) -> NeoKey 1..4 -> 16-LED strip   (20 pixels, GRB)
    NeoKey switches on BUTTON_GPIOS, active low (S+ to GPIO, S- to GND)
    Stemma QT seesaw encoders on I2C at ENCODER_I2C_ADDRS

Requires: adafruit-blinka, adafruit-circuitpython-neopixel-spi,
adafruit-circuitpython-seesaw. SPI and I2C must be enabled in raspi-config.
"""

from __future__ import annotations

import signal
import time

import board
import digitalio
import neopixel_spi
from adafruit_seesaw import digitalio as seesaw_digitalio
from adafruit_seesaw import rotaryio, seesaw

from config import (
    BRIGHTNESS,
    BUTTON_GPIOS,
    DEBOUNCE_S,
    ENCODER_I2C_ADDRS,
    ENCODER_MAX_SANE_DELTA,
    ENCODER_SWITCH_PIN,
    NUM_BUTTONS,
    NUM_ENCODERS,
    NUM_PIXELS,
)
from hal.base import Board


class _Debounced:
    """Active-low input with a simple time-based debounce."""

    def __init__(self, read) -> None:
        self._read = read
        self.pressed = False
        self._last_change = 0.0

    def update(self, now: float) -> None:
        raw = not self._read()
        if raw != self.pressed and now - self._last_change > DEBOUNCE_S:
            self._last_change = now
            self.pressed = raw


class PiBoard(Board):
    def __init__(self) -> None:
        self.pixels: list[tuple[int, int, int]] = [(0, 0, 0)] * NUM_PIXELS
        self.buttons: list[bool] = [False] * NUM_BUTTONS
        self.encoder_buttons: list[bool] = [False] * NUM_ENCODERS

        self._strip = neopixel_spi.NeoPixel_SPI(
            board.SPI(),  # data out on MOSI = GPIO10
            NUM_PIXELS,
            brightness=BRIGHTNESS,
            auto_write=False,
            pixel_order=neopixel_spi.GRB,
        )
        self._shown: list[tuple[int, int, int]] | None = None

        self._button_ios = []
        self._button_inputs = []
        for gpio in BUTTON_GPIOS:
            io = digitalio.DigitalInOut(getattr(board, f"D{gpio}"))
            io.direction = digitalio.Direction.INPUT
            io.pull = digitalio.Pull.UP
            self._button_ios.append(io)
            self._button_inputs.append(_Debounced(lambda io=io: io.value))

        i2c = board.I2C()
        self._encoders = []
        self._enc_switches = []
        self._enc_raw_last: list[int] = []
        self._enc_positions: list[int] = [0] * NUM_ENCODERS
        for addr in ENCODER_I2C_ADDRS:
            ss = seesaw.Seesaw(i2c, addr=addr)
            enc = rotaryio.IncrementalEncoder(ss)
            ss.pin_mode(ENCODER_SWITCH_PIN, ss.INPUT_PULLUP)
            sw = seesaw_digitalio.DigitalIO(ss, ENCODER_SWITCH_PIN)
            self._encoders.append(enc)
            self._enc_switches.append(_Debounced(lambda sw=sw: sw.value))
            self._enc_raw_last.append(enc.position)

        self._running = True
        # systemd stops the service with SIGTERM; exit the loop cleanly.
        signal.signal(signal.SIGTERM, lambda *_: self._stop())

    def _stop(self) -> None:
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    # --- public API ---------------------------------------------------------

    def encoder_position(self, idx: int) -> int:
        return self._enc_positions[idx]

    def show(self) -> None:
        # Only push over SPI when something changed.
        if self.pixels == self._shown:
            return
        for i, color in enumerate(self.pixels):
            self._strip[i] = color
        self._strip.show()
        self._shown = list(self.pixels)

    def poll(self) -> None:
        now = time.monotonic()

        for i, inp in enumerate(self._button_inputs):
            inp.update(now)
            self.buttons[i] = inp.pressed

        for i, enc in enumerate(self._encoders):
            raw = enc.position
            delta = raw - self._enc_raw_last[i]
            self._enc_raw_last[i] = raw
            if abs(delta) <= ENCODER_MAX_SANE_DELTA:
                self._enc_positions[i] += delta
            # else: I2C glitch — resync to the new raw value and drop it

            self._enc_switches[i].update(now)
            self.encoder_buttons[i] = self._enc_switches[i].pressed

    def shutdown(self) -> None:
        self._strip.fill((0, 0, 0))
        self._strip.show()
        self._strip.deinit()
        for io in self._button_ios:
            io.deinit()
