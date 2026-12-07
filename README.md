# Minodu Map

Resources and Firmware for the Media Access Point of the Minodu LCN.

The firmware runs on a Raspberry Pi with 2 Stemma QT encoders, 4 illuminated NeoKey buttons and a 16-pixel RGB LED strip. A Pygame-based emulator lets you develop locally on macOS without the hardware — see below.

See [`CLAUDE.md`](./CLAUDE.md) for the full feature spec, control mapping, and implementation plan.

## Local development on macOS

Dependencies and the virtualenv are managed with [uv](https://docs.astral.sh/uv/).

Install uv once (if you don't have it):

```shell
curl -LsSf https://astral.sh/uv/install.sh | sh
# or: brew install uv
```

From the repo root, create the venv and install deps:

```shell
uv sync
```

This creates `.venv/`, installs the project with its `dev` dependency group (pygame), and pins versions in `uv.lock`. Re-run `uv sync` any time `pyproject.toml` changes.

Run the app on the emulator:

```shell
uv run python src/main.py              # auto-detects: emulator unless on a Pi
uv run python src/main.py --hw emulator
```

The same `src/main.py` runs on both targets; only the board implementation differs (`src/hal/emulator/` vs `src/hal/pi/`). Pick one with `--hw emulator|pi` or the `MINODU_HW` env var; without either, it uses the Pi HAL when `/proc/device-tree/model` says Raspberry Pi.

(`uv run` auto-syncs if the lockfile is out of date and runs the command inside the project venv — no manual `source .venv/bin/activate` needed. If you prefer activating, `source .venv/bin/activate` still works.)

A window opens with the 16 strip LEDs, 4 button LEDs and 2 encoder dials.

**Controls**

| Input                         | Keyboard                    | Mouse                                          |
| ----------------------------- | --------------------------- | ---------------------------------------------- |
| Button 1-4                    | `1` `2` `3` `4`             | click the button LED                           |
| Left encoder rotate           | `A` / `D`                   | scroll wheel, or drag up (CW) / down (CCW)     |
| Left encoder click            | `S`                         | left-click the dial                            |
| Right encoder rotate          | `←` / `→`                   | scroll wheel, or drag up (CW) / down (CCW)     |
| Right encoder click           | `↓`                         | left-click the dial                            |
| Quit                          | `Q` or `Esc`                | close window                                   |

The demo app wired to the emulator: buttons 1-4 switch modes (agri-FR, agri-KAB, forum, weather), the left encoder scrolls a selection along the strip, the right encoder adjusts a volume floor, and the right-encoder click toggles mute. Every event is logged to the console.

## On the Raspberry Pi

The hardware libraries (blinka, neopixel-spi, seesaw, rpi-lgpio, spidev) are regular dependencies with a Linux-ARM platform marker, so they install automatically on the Pi and are skipped on the Mac:

```shell
uv sync
uv run python src/main.py        # auto-detects the Pi; or --hw pi
```

See [`hardware/README.md`](./hardware/README.md) for sound-card setup, I2C/SPI configuration and the systemd service template. The hardware test scripts live in [`hardware/tests/`](./hardware/tests/).
