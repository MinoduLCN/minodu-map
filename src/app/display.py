"""Render the state machine onto the 4 button LEDs + 16-pixel strip."""

from __future__ import annotations

import math

from app.state import MODES, AudioStatus, Idle, StateMachine
from config import MODE_COLORS, NUM_BUTTONS, NUM_STRIP, STRIP_START, VOLUME_OVERLAY_S

Color = tuple[int, int, int]

OFF: Color = (0, 0, 0)
VOLUME_WHITE: Color = (200, 200, 200)
ERROR_RED: Color = (255, 0, 0)
PROGRESS_WHITE: Color = (70, 70, 70)  # dimmer than the selected pixel so the position stands out


def dim(color: Color, factor: float) -> Color:
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def is_animated(sm: StateMachine, now: float, volume_changed_at: float) -> bool:
    """True while the LEDs change without a state change (needs a redraw every tick)."""
    status = sm.current.audio.status
    animated = (AudioStatus.LOADING, AudioStatus.PAUSED, AudioStatus.ERROR)
    return status in animated or now - volume_changed_at < VOLUME_OVERLAY_S


def render(sm: StateMachine, pixels: list[Color], now: float, volume_changed_at: float) -> None:
    state = sm.current
    for i in range(NUM_BUTTONS):
        base = MODE_COLORS[MODES[i].name]
        if isinstance(state, Idle):
            pixels[i] = dim(base, 0.4)  # nothing chosen yet: all equally inviting
        else:
            pixels[i] = base if isinstance(state, MODES[i]) else dim(base, 0.15)
    pixels[STRIP_START : STRIP_START + NUM_STRIP] = _strip(sm, now, volume_changed_at)


def _strip(sm: StateMachine, now: float, volume_changed_at: float) -> list[Color]:
    # Volume overlay right after the right knob was turned.
    if now - volume_changed_at < VOLUME_OVERLAY_S:
        lit = round(NUM_STRIP * sm.volume / 100)
        return [VOLUME_WHITE if i < lit else dim(VOLUME_WHITE, 0.05) for i in range(NUM_STRIP)]

    state = sm.current
    strip = [OFF] * NUM_STRIP
    if isinstance(state, Idle):
        return strip

    base = MODE_COLORS[state.name]
    status = state.audio.status
    n = state.item_count(sm)

    if status is AudioStatus.ERROR:
        # API unreachable: red wave running along the whole strip
        return [dim(ERROR_RED, 0.08 + 0.6 * max(0.0, math.sin(now * 6 - i * 0.6)) ** 4) for i in range(NUM_STRIP)]

    if n == 0:
        if status is AudioStatus.LOADING:
            # item list still loading: dot bouncing back and forth
            strip[int((math.sin(now * 4) + 1) / 2 * (NUM_STRIP - 1) + 0.5)] = base
            return strip
        return [dim(base, 0.05)] * NUM_STRIP

    # Up to 16 items: one pixel per item, pixels past the end stay dark.
    # Longer lists: the whole strip is a scrollbar over the whole list (see _thumb).
    for i in range(min(NUM_STRIP, n)):
        strip[i] = dim(base, 0.12)

    if status in (AudioStatus.PLAYING, AudioStatus.PAUSED):
        _paint_progress(strip, state.audio.progress)

    if status is AudioStatus.LOADING:
        thumb = dim(base, 0.3 + 0.7 * (math.sin(now * 12) + 1) / 2)  # fast pulse
    elif status is AudioStatus.PAUSED:
        if int(now * 2) % 2:  # slow blink; off-phase shows what's underneath
            return strip
        thumb = base
    elif status is AudioStatus.ENDED:
        thumb = dim(base, 0.5)
    else:  # READY / PLAYING
        thumb = base
    for i, weight in _thumb(state.selected, n):
        strip[i] = _mix(strip[i], thumb, weight)
    return strip


def _thumb(selected: int, n: int) -> list[tuple[int, float]]:
    """(pixel, weight) pairs marking the selected item.

    Lists longer than the strip map the selection onto pixels 0..15 and split it
    over two neighbouring pixels, so every knob click moves the light a little.
    """
    if n <= NUM_STRIP:
        return [(selected, 1.0)]
    pos = selected * (NUM_STRIP - 1) / (n - 1)
    i = int(pos)
    frac = pos - i
    return [(i, 1.0 - frac), (i + 1, frac)] if frac > 0 else [(i, 1.0)]


def _paint_progress(strip: list[Color], progress: float) -> None:
    """White bar from the left over the whole strip; the last pixel fades in."""
    filled = progress * NUM_STRIP
    for i in range(NUM_STRIP):
        part = max(0.0, min(1.0, filled - i))
        if part > 0:
            strip[i] = _mix(strip[i], PROGRESS_WHITE, part)


def _mix(a: Color, b: Color, t: float) -> Color:
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))
