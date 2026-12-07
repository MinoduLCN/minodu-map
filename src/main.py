"""minodu-map entry point — shared app logic for the emulator and the real device.

The app only talks to the `Board` interface (hal/base.py). Which implementation
is used is picked at startup:
    --hw emulator   pygame window (hal/emulator/)
    --hw pi         real hardware on the Raspberry Pi (hal/pi/)
Without --hw, the MINODU_HW env var is used; otherwise it auto-detects a
Raspberry Pi and falls back to the emulator.

Current demo app:
    - 4 button LEDs lit in each mode's color (active mode brighter)
    - 16-pixel strip rendering a scroll indicator: a dim bar in the mode color
      with one bright pixel at the current scroll position
    - Right-encoder press toggles mute; mute is shown as all-dim strip
    - A console log line for every button press / encoder click

Run from the repo root:
    uv run python src/main.py               # auto-detect
    uv run python src/main.py --hw emulator
    uv run python src/main.py --hw pi
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from config import BUTTON_MODES, MODE_COLORS, NUM_BUTTONS, NUM_STRIP, STRIP_START, TICK_S
from hal.base import Board

HW_CHOICES = ("emulator", "pi")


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


def dim(color: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--hw",
        choices=HW_CHOICES,
        default=os.environ.get("MINODU_HW") or ("pi" if is_raspberry_pi() else "emulator"),
        help="board implementation to run on (default: $MINODU_HW or auto-detect)",
    )
    args = parser.parse_args()

    board = make_board(args.hw)
    try:
        run(board)
    except KeyboardInterrupt:
        pass
    finally:
        board.shutdown()
    print("bye", flush=True)
    return 0


def run(board: Board) -> None:

    mode_idx = 0
    scroll = 0
    volume = 50  # 0..100
    muted = False

    # edge-tracking state
    prev_buttons = [False] * NUM_BUTTONS
    prev_enc_pos = [board.encoder_position(0), board.encoder_position(1)]
    prev_enc_btn = [False, False]

    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    log(f"running on {type(board).__name__} — press buttons 1-4, spin encoders")

    next_tick = time.monotonic()
    while board.running:
        board.poll()

        # button edges
        for i in range(NUM_BUTTONS):
            if board.buttons[i] and not prev_buttons[i]:
                mode_idx = i
                scroll = 0
                log(f"button {i + 1} → mode = {BUTTON_MODES[i]}")
            prev_buttons[i] = board.buttons[i]

        # left encoder → scroll
        pos0 = board.encoder_position(0)
        if pos0 != prev_enc_pos[0]:
            delta = pos0 - prev_enc_pos[0]
            prev_enc_pos[0] = pos0
            scroll = (scroll + delta) % NUM_STRIP
            log(f"scroll → {scroll}")

        # left encoder press → "select"
        if board.encoder_buttons[0] and not prev_enc_btn[0]:
            log(f"select item {scroll} in {BUTTON_MODES[mode_idx]}")
        prev_enc_btn[0] = board.encoder_buttons[0]

        # right encoder → volume
        pos1 = board.encoder_position(1)
        if pos1 != prev_enc_pos[1]:
            delta = pos1 - prev_enc_pos[1]
            prev_enc_pos[1] = pos1
            volume = max(0, min(100, volume + delta * 5))
            log(f"volume → {volume}")

        # right encoder press → mute
        if board.encoder_buttons[1] and not prev_enc_btn[1]:
            muted = not muted
            log(f"mute → {muted}")
        prev_enc_btn[1] = board.encoder_buttons[1]

        # --- paint LEDs -----------------------------------------------------
        active_mode = BUTTON_MODES[mode_idx]
        for i, mode in enumerate(BUTTON_MODES):
            base = MODE_COLORS[mode]
            board.pixels[i] = base if i == mode_idx else dim(base, 0.15)

        base = MODE_COLORS[active_mode]
        strip_dim = dim(base, 0.08) if not muted else (10, 10, 10)
        for i in range(NUM_STRIP):
            board.pixels[STRIP_START + i] = strip_dim
        if not muted:
            vol_fill = int(NUM_STRIP * (volume / 100))
            # faint "volume floor" rendered as a brighter tail from the left
            for i in range(vol_fill):
                board.pixels[STRIP_START + i] = dim(base, 0.25)
            board.pixels[STRIP_START + scroll] = base

        board.show()

        next_tick += TICK_S
        time.sleep(max(0.0, next_tick - time.monotonic()))
        next_tick = max(next_tick, time.monotonic() - TICK_S)


if __name__ == "__main__":
    sys.exit(main())
