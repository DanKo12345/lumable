from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

from app import software_effects as sfx

RGB = tuple[int, int, int]

# A user-built ("DIY") effect is a looping timeline of colour steps. Each step
# fades in from the previous colour over ``transition_ms`` (0 = instant cut),
# then holds its colour for ``hold_ms``. After the last step it loops back to the
# first (the first step's transition fades from the last step's colour). It's all
# pure maths here so it can stream to any controller via the colour-stream engine.
#
# Colours are crossfaded and dimmed the way the software effects do it: a fade
# keeps its light instead of sinking to a dull half-power mix in the middle, and
# brightness changes follow the eye rather than the LED's linear output.

MIN_STEPS = 2
MAX_STEPS = 12
MIN_MS = 0
MAX_MS = 10_000
# The shortest step the editor offers. A step of 0 s would never be seen: the
# strip is fed every 70 ms, and a zero-length fade is skipped entirely.
MIN_STEP_MS = 100
# How many effects the library keeps.
MAX_SAVED = 8

# How each step's duration is spent. "smooth" fades for the whole step, so the
# colour never rests; "fade_hold" fades for part of it and then holds the colour;
# "cut" switches at once and holds.
TRANSITIONS: tuple[str, ...] = ("smooth", "fade_hold", "cut")
_FADE_SHARE = {"smooth": 1.0, "fade_hold": 0.4, "cut": 0.0}

# Each step may carry a per-step "motion" that modulates its colour's brightness
# while it's on-screen (during its whole transition + hold span), reusing the
# software-effect generators. "none" leaves the colour steady. One motion cycle
# spans MOTION_PERIOD_MS so the liveliness reads the same regardless of step length.
MOTION_KEYS: tuple[str, ...] = (
    "none",
    "breathe",
    "pulse",
    "twinkle",
    "flicker",
    "fade_in",
    "fade_out",
    "strobe",
)
MOTION_PERIOD_MS = 1500
_MOTION_FUNCS = {
    "breathe": sfx.breathing,
    "pulse": sfx.heartbeat,
    "strobe": sfx.strobe,
}

# Flashing stays at or below the software effects' three flashes a second at any
# speed. A flash is a change away and back, so a colour that differs from the
# one before it is shown for at least a sixth of a second, and the motions that
# flash are slowed down, on their own, once the speed would take them past it.
MIN_CHANGE_MS = 1000.0 / (2.0 * sfx.MAX_FLASHES_PER_SECOND)
_FLASHES_PER_MOTION_CYCLE = {
    "strobe": sfx.FLASHES_PER_CYCLE,
    "pulse": 2,     # lub-dub
    "twinkle": 3,   # up to three sparkles a cycle
    "flicker": 2,   # four noise swings, up and down
}


def clean_transition(value: object) -> str:
    """A stored or shared transition, falling back to "smooth" when unknown."""
    return value if isinstance(value, str) and value in TRANSITIONS else "smooth"


def step_timing(transition: str, duration_ms: int) -> tuple[int, int]:
    """``(transition_ms, hold_ms)`` of a step lasting ``duration_ms``."""
    duration_ms = max(0, int(duration_ms))
    fade = round(duration_ms * _FADE_SHARE[clean_transition(transition)])
    return fade, duration_ms - fade


@dataclass(frozen=True)
class DiyStep:
    rgb: RGB
    transition_ms: int      # fade-in time from the previous step's colour
    hold_ms: int            # time held at this step's colour
    motion: str = "none"    # per-step brightness motion (see MOTION_KEYS)


@dataclass(frozen=True)
class DiyEffect:
    steps: tuple[DiyStep, ...]
    speed: int = 50  # 0 = slowest, 100 = fastest (scales every duration)


def total_duration_ms(effect: DiyEffect) -> int:
    return sum(step.transition_ms + step.hold_ms for step in effect.steps)


def timeline_stops(effect: DiyEffect) -> tuple[tuple[float, RGB], ...]:
    """Gradient stops that describe the real, duration-weighted DIY timeline."""
    total = total_duration_ms(effect)
    if not effect.steps:
        return ((0.0, (40, 40, 44)), (1.0, (40, 40, 44)))
    if total <= 0:
        color = effect.steps[0].rgb
        return ((0.0, color), (1.0, color))

    stops: list[tuple[float, RGB]] = []
    cursor = 0
    previous = effect.steps[-1].rgb
    for step in effect.steps:
        start = cursor / total
        if step.transition_ms > 0:
            stops.append((start, previous))
            cursor += step.transition_ms
            stops.append((cursor / total, step.rgb))
        else:
            # The preceding hold already ends at this same position. Two colours
            # at one stop make the preview show the same hard cut as playback.
            stops.append((start, step.rgb))
        cursor += step.hold_ms
        stops.append((cursor / total, step.rgb))
        previous = step.rgb
    return tuple(stops)


def preview_stops(effect: DiyEffect, samples_per_fade: int = 8) -> tuple[tuple[float, RGB], ...]:
    """:func:`timeline_stops` with every fade sampled as playback mixes it.

    A gradient drawn straight between two stops mixes them linearly and shows
    the dull middle that playback no longer has.
    """
    stops = timeline_stops(effect)
    out: list[tuple[float, RGB]] = [stops[0]]
    for (start, first), (end, second) in pairwise(stops):
        if end > start and first != second:
            for index in range(1, samples_per_fade):
                frac = index / samples_per_fade
                out.append((start + (end - start) * frac, sfx.blend(first, second, frac)))
        if end <= out[-1][0]:
            if second == out[-1][1]:
                continue
            # A cut: two colours at one place. A gradient keeps only the last
            # colour given for a position, which would turn the cut into a
            # fade, so the new colour starts a hair later.
            end = out[-1][0] + _CUT_WIDTH
        out.append((end, second))
    return tuple(out)


_CUT_WIDTH = 1e-4


def timeline_boundaries(effect: DiyEffect) -> tuple[float, ...]:
    """End position of every step except the last, in the 0..1 timeline."""
    total = total_duration_ms(effect)
    if total <= 0:
        return ()
    cursor = 0
    boundaries: list[float] = []
    for step in effect.steps[:-1]:
        cursor += step.transition_ms + step.hold_ms
        boundaries.append(cursor / total)
    return tuple(boundaries)


def duration_scale(speed: int) -> float:
    """Multiplier applied to every duration: higher speed → shorter (faster).

    speed 0 → 2.0× (slow), 50 → ~1.2×, 100 → 0.4× (fast).
    """
    speed = max(0, min(100, int(speed)))
    return 2.0 - (speed / 100.0) * 1.6


def playback_scale(effect: DiyEffect) -> float:
    """The multiplier actually played: :func:`duration_scale`, held back just
    enough that no colour change comes faster than :data:`MIN_CHANGE_MS`."""
    scale = duration_scale(effect.speed)
    shortest = _shortest_colour_ms(effect.steps)
    if shortest > 0:
        scale = max(scale, MIN_CHANGE_MS / shortest)
    return scale


def _shortest_colour_ms(steps: tuple[DiyStep, ...]) -> int:
    """The shortest time one colour is on before the next one takes over.

    Steps of the same colour in a row are one colour on the strip, so their
    times add up; the loop wraps from the last step to the first.
    """
    starts = [index for index, step in enumerate(steps) if step.rgb != steps[index - 1].rgb]
    shortest = 0
    for position, start in enumerate(starts):
        end = starts[(position + 1) % len(starts)]
        length, index = 0, start
        while True:
            length += steps[index].transition_ms + steps[index].hold_ms
            index = (index + 1) % len(steps)
            if index == end:
                break
        if length > 0 and (shortest == 0 or length < shortest):
            shortest = length
    return shortest


def cycle_seconds(effect: DiyEffect) -> float:
    """How long one loop really takes, speed applied."""
    return total_duration_ms(effect) * playback_scale(effect) / 1000.0


def _motion_period_ms(motion: str, scale: float) -> float:
    """One motion cycle on the raw timeline, stretched for a flashing motion so
    that, played at ``scale``, it stays within the flash limit."""
    flashes = _FLASHES_PER_MOTION_CYCLE.get(motion)
    if flashes is None or scale <= 0:
        return float(MOTION_PERIOD_MS)
    shortest_wall_ms = flashes * 1000.0 / sfx.MAX_FLASHES_PER_SECOND
    return max(float(MOTION_PERIOD_MS), shortest_wall_ms / scale)


def _apply_motion(motion: str, rgb: RGB, t_in_step_ms: float, span_ms: float, t_ms: float, scale: float) -> RGB:
    """Modulate ``rgb`` by the step's motion ``t_in_step_ms`` into the step.

    ``t_ms`` is the unwrapped time, so flame and sparkles never repeat.
    """
    progress = max(0.0, min(1.0, t_in_step_ms / span_ms)) if span_ms > 0 else 1.0
    if motion == "fade_in":
        return sfx.dim(rgb, 0.08 + 0.92 * progress)
    if motion == "fade_out":
        return sfx.dim(rgb, 1.0 - 0.92 * progress)
    period = _motion_period_ms(motion, scale)
    if motion == "flicker":
        t = t_ms / period * 4.0
        level = 0.62 + 0.48 * (sfx.noise(t) - 0.5) + 0.20 * (sfx.noise(t * 3.7 + 9.0) - 0.5)
        return sfx.dim(rgb, max(0.25, min(1.0, level)))
    if motion == "twinkle":
        return sfx.twinkle(t_ms / period, rgb)
    func = _MOTION_FUNCS.get(motion)
    if func is None:
        return rgb
    # Breath, pulse and strobe start afresh with every step. A breath starts
    # at its fullest, so the colour arrives at full strength and then breathes.
    offset = 0.5 if motion == "breathe" else 0.0
    return func(t_in_step_ms / period + offset, rgb)


def color_at(effect: DiyEffect, t_ms: float) -> RGB:
    """Colour of the looping animation at time ``t_ms`` (raw, speed not applied)."""
    steps = effect.steps
    if not steps:
        return (0, 0, 0)
    scale = playback_scale(effect)
    total = total_duration_ms(effect)
    if total <= 0:
        return _apply_motion(steps[0].motion, steps[0].rgb, 0.0, 0.0, t_ms, scale)
    t = t_ms % total
    for index, step in enumerate(steps):
        span = step.transition_ms + step.hold_ms
        if t < span:
            if t >= step.transition_ms:
                return _apply_motion(step.motion, step.rgb, t, span, t_ms, scale)
            # A fade starts from where the previous step really left off, its
            # motion included (the loop wraps: the first step follows the
            # last), and brings this step's motion in as it goes, so a dimmed
            # or breathing step neither jumps at its end nor at its start.
            previous = steps[index - 1]
            previous_span = previous.transition_ms + previous.hold_ms
            left_off = _apply_motion(previous.motion, previous.rgb, previous_span, previous_span, t_ms - t, scale)
            frac = t / step.transition_ms
            base = sfx.blend(left_off, step.rgb, frac)
            return sfx.blend(base, _apply_motion(step.motion, base, t, span, t_ms, scale), frac)
        t -= span
    return _apply_motion(steps[-1].motion, steps[-1].rgb, 0.0, 0.0, t_ms, scale)


def frames(effect: DiyEffect, interval_ms: int) -> list[RGB]:
    """One loop sampled at ``interval_ms`` (speed applied). Handy for preview and
    for feeding a fixed-rate stream. Always returns at least one frame."""
    interval_ms = max(1, int(interval_ms))
    scale = playback_scale(effect)
    scaled_total = total_duration_ms(effect) * scale
    if scaled_total <= 0:
        return [color_at(effect, 0.0)]
    out: list[RGB] = []
    elapsed = 0.0
    while elapsed < scaled_total:
        # Convert the (speed-scaled) wall-clock position back to raw timeline.
        out.append(color_at(effect, elapsed / scale))
        elapsed += interval_ms
    return out or [color_at(effect, 0.0)]
