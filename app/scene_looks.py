"""What each captured Govee scene looks like, for the effect preview.

The scenes run on the strip itself; the app cannot read them back. These looks
are drawn from what each one shows on an H617A: its colours and the way they
move. They are approximations for choosing a scene, not a simulation of it.

Pure and Qt-free: ``color_at(look, phase, x)`` gives the colour at position
``x`` (0 = left end, 1 = right end) at ``phase`` (cycles, looping at 1.0), so the
preview widget only has to paint slices and the tests can check the motion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

RGB = tuple[int, int, int]

# How the colours move:
#   drift    the palette flows along the strip
#   rise     the whole strip passes through the palette and back (sunrise/sunset)
#   flicker  flame: warm palette with fast, uneven brightness along the strip
#   twinkle  a dark sky with points that light up and fade at random places
#   meteor   bright heads crossing a dark sky, each with a fading tail
#   flash    a dim sky, now and then lit end to end by a short double flash
#   wave     bands of light rolling along the strip over a base colour
#   whole    the whole strip one colour at a time, passing through the palette
#   segments the strip's own DIY animations over 15 painted segments:
#     rotate / rotate_back / cycle / blend / sparkle / breathe
MOTIONS = ("drift", "rise", "flicker", "twinkle", "meteor", "flash", "wave", "whole")
SEGMENT_MOTIONS = ("rotate", "rotate_back", "cycle", "blend", "sparkle", "breathe")
_DIY_MOTIONS = {
    "clockwise": "rotate",
    "counter_clockwise": "rotate_back",
    "cycle": "cycle",
    "gradient": "blend",
    "twinkle": "sparkle",
    "breathe": "breathe",
}


@dataclass(frozen=True)
class SceneLook:
    palette: tuple[RGB, ...]
    motion: str
    cycle_seconds: float


_LOOKS: dict[str, SceneLook] = {
    "sunrise": SceneLook(((40, 6, 30), (190, 40, 10), (255, 120, 20), (255, 200, 90)), "rise", 9.0),
    "sunset": SceneLook(((255, 170, 60), (240, 80, 20), (170, 30, 70), (40, 10, 60)), "rise", 9.0),
    # Played by the app, not the strip: one colour at a time, a lap in 12 s.
    "smooth_rainbow": SceneLook(
        ((255, 0, 0), (255, 255, 0), (0, 255, 0), (0, 255, 255), (0, 0, 255), (255, 0, 255)), "whole", 12.0
    ),
    "rainbow": SceneLook(
        ((255, 0, 0), (255, 160, 0), (255, 255, 0), (0, 255, 0), (0, 160, 255), (60, 0, 255), (200, 0, 255)),
        "drift", 6.0,
    ),
    "forest": SceneLook(((10, 90, 20), (60, 160, 30), (150, 200, 40), (20, 120, 60)), "drift", 10.0),
    "aurora": SceneLook(((0, 170, 110), (0, 220, 170), (40, 90, 230), (140, 40, 210)), "wave", 8.0),
    "aurora_b": SceneLook(((90, 40, 220), (0, 200, 150), (20, 120, 255), (200, 60, 200)), "wave", 7.0),
    "lightning_a": SceneLook(((20, 25, 70), (235, 240, 255)), "flash", 3.0),
    "lightning_b": SceneLook(((40, 10, 70), (220, 200, 255)), "flash", 2.2),
    "starry_sky": SceneLook(((5, 8, 40), (255, 250, 220)), "twinkle", 5.0),
    "meteor_shower": SceneLook(((4, 6, 30), (190, 220, 255)), "meteor", 2.6),
    "moonlight": SceneLook(((15, 25, 80), (120, 150, 230), (200, 210, 255)), "drift", 14.0),
    "spring": SceneLook(((120, 230, 80), (255, 150, 200), (255, 230, 90), (60, 200, 140)), "drift", 9.0),
    "summer": SceneLook(((255, 200, 0), (0, 200, 255), (255, 120, 0), (0, 230, 160)), "drift", 7.0),
    "fall": SceneLook(((200, 70, 0), (255, 140, 0), (150, 30, 10), (230, 180, 40)), "drift", 10.0),
    "winter": SceneLook(((180, 220, 255), (60, 120, 255), (240, 250, 255), (100, 170, 230)), "drift", 11.0),
    "fire": SceneLook(((180, 20, 0), (255, 80, 0), (255, 150, 10), (255, 210, 60)), "flicker", 1.6),
    "volcano_a": SceneLook(((120, 0, 0), (255, 40, 0), (255, 110, 0)), "flicker", 2.2),
    "volcano_b": SceneLook(((80, 0, 20), (230, 30, 10), (255, 140, 0), (180, 0, 60)), "flicker", 2.6),
    "wave": SceneLook(((0, 60, 180), (0, 160, 255), (120, 230, 255)), "wave", 4.0),
    "deep_sea": SceneLook(((0, 10, 70), (0, 60, 140), (0, 120, 150)), "wave", 9.0),
    "ripple": SceneLook(((0, 90, 160), (60, 200, 255)), "wave", 3.0),
    "stream": SceneLook(((0, 140, 200), (90, 220, 230), (0, 100, 170)), "drift", 5.0),
    "downpour": SceneLook(((20, 40, 90), (140, 170, 230)), "meteor", 1.4),
    "glacier": SceneLook(((150, 220, 255), (60, 160, 255), (230, 250, 255)), "drift", 12.0),
    "karst_cave": SceneLook(((20, 60, 70), (0, 150, 140), (90, 40, 130)), "wave", 10.0),
    "gobi_desert": SceneLook(((200, 120, 40), (240, 170, 70), (170, 90, 30)), "drift", 12.0),
    "desert_b": SceneLook(((230, 140, 50), (255, 190, 90), (190, 80, 20)), "wave", 9.0),
    "sand_grains": SceneLook(((150, 90, 30), (255, 200, 110)), "twinkle", 3.5),
    "sunny": SceneLook(((255, 220, 80), (255, 170, 30), (255, 245, 170)), "drift", 8.0),
    "flower_field": SceneLook(((255, 60, 120), (255, 200, 0), (170, 60, 255), (255, 120, 40), (60, 200, 90)), "drift", 8.0),
    "cherry_blossoms": SceneLook(((255, 150, 190), (255, 200, 220), (230, 80, 140)), "twinkle", 5.0),
    "cornfield": SceneLook(((220, 190, 40), (120, 170, 30), (250, 220, 90)), "wave", 8.0),
    "tree_shadow": SceneLook(((20, 70, 20), (120, 170, 60), (240, 220, 140)), "wave", 7.0),
    "flying": SceneLook(((0, 120, 255), (255, 255, 255), (0, 200, 255)), "meteor", 3.2),
}


def _pattern_looks() -> dict[str, SceneLook]:
    from app.ble_drivers.govee_h617a_diy import PATTERN_PRESETS

    return {
        key: SceneLook(pattern.segment_colors(), _DIY_MOTIONS[pattern.animation], 12.0 - pattern.speed * 0.09)
        for _code, key, pattern in PATTERN_PRESETS
    }


_PATTERN_LOOKS = _pattern_looks()


def look_for(effect_key: str) -> SceneLook | None:
    """The look of a Govee scene or DIY pattern, by its effect key, or None."""
    if effect_key in _PATTERN_LOOKS:
        return _PATTERN_LOOKS[effect_key]
    if not effect_key.startswith("govee_"):
        return None
    return _LOOKS.get(effect_key.removeprefix("govee_"))


def pattern_keys() -> tuple[str, ...]:
    return tuple(_PATTERN_LOOKS)


def scene_keys() -> tuple[str, ...]:
    return tuple(_LOOKS)


def _mix(a: RGB, b: RGB, t: float) -> RGB:
    t = min(1.0, max(0.0, t))
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _scale(color: RGB, level: float) -> RGB:
    level = min(1.0, max(0.0, level))
    return tuple(round(channel * level) for channel in color)  # type: ignore[return-value]


def _along(palette: tuple[RGB, ...], position: float) -> RGB:
    """The palette as a loop, sampled smoothly at ``position`` (cycles)."""
    count = len(palette)
    scaled = (position % 1.0) * count
    index = int(scaled) % count
    frac = scaled - int(scaled)
    eased = frac * frac * (3.0 - 2.0 * frac)
    return _mix(palette[index], palette[(index + 1) % count], eased)


def _noise(seed: float) -> float:
    """Deterministic value in [0, 1): the same input gives the same output on every machine."""
    value = math.sin(seed * 12.9898 + 78.233) * 43758.5453
    return value - math.floor(value)


def _smooth_noise(x: float) -> float:
    base = math.floor(x)
    frac = x - base
    eased = frac * frac * (3.0 - 2.0 * frac)
    return _noise(base) + (_noise(base + 1.0) - _noise(base)) * eased


def _segment_color(segments: tuple[RGB, ...], motion: str, phase: float, x: float) -> RGB:
    """A DIY animation: ``segments`` are the 15 painted colours, left to right."""
    count = len(segments)
    position = x * count
    if motion == "rotate":
        position -= phase * count
    elif motion == "rotate_back":
        position += phase * count
    elif motion == "cycle":
        position += math.floor(phase * count)
    if motion == "blend":
        # Neighbouring segments blend into one another while the whole flows.
        return _along(segments, x - phase * 0.5)
    index = math.floor(position) % count
    frac = position - math.floor(position)
    # LEDs under a diffuser: a segment's edge softens into the next one.
    color = _mix(segments[index], segments[(index + 1) % count], max(0.0, frac - 0.8) * 5.0)
    if motion == "sparkle":
        life = (phase * 3.0 + _noise(index * 2.3)) % 1.0
        return _scale(color, 0.25 + 0.75 * max(0.0, 1.0 - abs(life - 0.5) * 2.5))
    if motion == "breathe":
        return _scale(color, 0.15 + 0.85 * (0.5 - 0.5 * math.cos(phase * 2.0 * math.pi)))
    return color


def color_at(look: SceneLook, phase: float, x: float) -> RGB:
    """The colour at strip position ``x`` (0..1) at ``phase`` (cycles)."""
    phase %= 1.0
    x = min(1.0, max(0.0, x))
    palette = look.palette
    motion = look.motion
    if motion == "drift":
        return _along(palette, x * 0.8 - phase)
    if motion == "rise":
        # Out through the palette and back, the strip's ends a step apart.
        swing = 0.5 - 0.5 * math.cos(phase * 2.0 * math.pi)
        stops = len(palette) - 1
        position = min(float(stops), max(0.0, swing * stops + (x - 0.5) * 0.6))
        index = min(stops - 1, int(position))
        return _mix(palette[index], palette[index + 1], position - index)
    if motion == "flicker":
        heat = _smooth_noise(x * 7.0 + phase * 23.0) * 0.6 + _smooth_noise(x * 17.0 - phase * 41.0) * 0.4
        color = _along(palette[:-1] or palette, heat * 0.9)
        return _mix(color, palette[-1], max(0.0, heat - 0.75) * 2.5)
    if motion == "twinkle":
        sky, star = palette[0], palette[-1]
        cell = math.floor(x * 24.0)
        offset = _noise(cell * 1.7)
        life = (phase + offset) % 1.0
        glow = max(0.0, 1.0 - abs(life - 0.5) * 3.5) if _noise(cell * 3.1 + 0.5) > 0.45 else 0.0
        # A soft point in the middle of its cell, not a block filling it.
        within = x * 24.0 - cell
        point = max(0.0, 1.0 - abs(within - 0.5) * 2.4)
        return _mix(sky, star, glow * point)
    if motion == "meteor":
        sky, head = palette[0], palette[-1]
        brightest = 0.0
        for lane in range(3):
            start = _noise(lane * 5.3)
            position = (phase * (1.0 + lane * 0.35) + start) % 1.0 * 1.4 - 0.2
            behind = position - x
            if 0.0 <= behind < 0.25:
                brightest = max(brightest, (1.0 - behind / 0.25) ** 2)
        return _mix(sky, head, brightest)
    if motion == "flash":
        sky, bolt = palette[0], palette[-1]
        strike = max(0.0, 1.0 - abs(phase - 0.62) * 40.0) + max(0.0, 1.0 - abs(phase - 0.70) * 28.0) * 0.7
        ripple = 0.85 + 0.15 * _smooth_noise(x * 5.0 + phase * 3.0)
        # Between strikes the clouds still drift, a little lighter here and there.
        cloud = _scale(sky, 0.7 + 0.5 * _smooth_noise(x * 3.0 + phase * 6.0))
        return _mix(cloud, bolt, min(1.0, strike) * ripple)
    if motion in SEGMENT_MOTIONS:
        return _segment_color(palette, motion, phase, x)
    if motion == "whole":
        return _along(palette, phase)
    if motion == "wave":
        base = _along(palette, phase * 0.5)
        crest = 0.5 + 0.5 * math.sin((x * 2.2 - phase * 2.0) * 2.0 * math.pi)
        other = _along(palette, phase * 0.5 + 0.5)
        return _mix(_scale(base, 0.55 + 0.45 * crest), other, crest * 0.35)
    return palette[0]
