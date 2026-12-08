"""H617A DIY patterns: colours painted on the strip's 15 segments, animated by
the strip itself.

The encoding follows govee-h617a-ble's Finger Sketch encoder (MIT, see
THIRD_PARTY_NOTICES), which reproduces 31 captured uploads exactly. One upload
is a header frame, one or more continuation frames (the last numbered 0xFF),
then the frame that switches the strip to DIY mode.

The patterns in ``PATTERN_PRESETS`` are LumaBLE's own designs. Once uploaded
they run on the strip, with nothing streamed from the computer.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import reduce
from operator import xor

RGB = tuple[int, int, int]
SEGMENTS = 15

ANIMATIONS: dict[str, int] = {
    "clockwise": 0x09,
    "counter_clockwise": 0x0A,
    "cycle": 0x02,
    "gradient": 0x13,
    "twinkle": 0x0F,
    "breathe": 0x14,
}
# The app's sentinel for "no background": unpainted segments stay dark.
_NO_BACKGROUND = (1, 1, 1)
_FIRST_FRAME_DATA = 14
_NEXT_FRAME_DATA = 17
UPLOAD_INTERVAL_SECONDS = 0.05


@dataclass(frozen=True)
class DiyPattern:
    animation: str
    speed: int  # 0-100
    groups: tuple[tuple[RGB, tuple[int, ...]], ...]  # (colour, zero-based segments)
    background: RGB | None = None
    background_brightness: int = 100  # 1-100

    def segment_colors(self) -> tuple[RGB, ...]:
        """What each of the 15 segments is painted, background included."""
        if self.background is None:
            fill = (0, 0, 0)
        else:
            level = self.background_brightness / 100
            fill = tuple(round(channel * level) for channel in self.background)
        colors = [fill] * SEGMENTS
        for color, segments in self.groups:
            for segment in segments:
                colors[segment] = color
        return tuple(colors)  # type: ignore[return-value]


def _frame(frame_type: int, command: int, data: list[int]) -> bytes:
    body = bytes((frame_type, command, *data)).ljust(19, b"\x00")
    return body + bytes((reduce(xor, body),))


def _byte(value, low: int, high: int, name: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


def _rgb(value) -> list[int]:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError("A colour has three channels")
    return [_byte(channel, 0, 255, "A colour channel") for channel in value]


def pattern_frames(pattern: DiyPattern) -> tuple[bytes, ...]:
    """The frames that upload ``pattern`` and switch the strip to it."""
    if pattern.animation not in ANIMATIONS:
        raise ValueError(f"Unknown DIY animation {pattern.animation!r}")
    speed = _byte(pattern.speed, 0, 100, "Speed")
    brightness = _byte(pattern.background_brightness, 1, 100, "Background brightness")
    background = list(_NO_BACKGROUND) if pattern.background is None else _rgb(pattern.background)
    if not 1 <= len(pattern.groups) <= SEGMENTS:
        raise ValueError("Paint at least one segment")
    payload = [ANIMATIONS[pattern.animation], speed, brightness, *background, len(pattern.groups)]
    painted: set[int] = set()
    for color, segments in pattern.groups:
        rgb = _rgb(color)
        if not 1 <= len(segments) <= SEGMENTS:
            raise ValueError("Each colour needs at least one segment")
        for segment in segments:
            _byte(segment, 0, SEGMENTS - 1, "A segment")
            if segment in painted:
                raise ValueError("A segment can only be painted once")
            painted.add(segment)
        payload.extend([len(segments), *rgb, *segments])
    # The header frame carries three bytes of its own; continuation frames
    # carry 17 payload bytes each, and there is always at least one.
    rest = payload[_FIRST_FRAME_DATA:]
    chunks = [rest[i : i + _NEXT_FRAME_DATA] for i in range(0, len(rest), _NEXT_FRAME_DATA)] or [[]]
    frames = [_frame(0xA3, 0x00, [0x01, 1 + len(chunks), 0x03, *payload[:_FIRST_FRAME_DATA]])]
    for index, chunk in enumerate(chunks, start=1):
        frames.append(_frame(0xA3, 0xFF if index == len(chunks) else index, chunk))
    frames.append(_frame(0x33, 0x05, [0x0A, 0x20, 0x03]))
    return tuple(frames)


def _each(color: RGB, *segments: int) -> tuple[RGB, tuple[int, ...]]:
    return (color, tuple(segments))


def _spectrum(count: int, start: float = 0.0) -> tuple[RGB, ...]:
    import colorsys

    colors = []
    for index in range(count):
        red, green, blue = colorsys.hsv_to_rgb((start + index / count) % 1.0, 1.0, 1.0)
        colors.append((round(red * 255), round(green * 255), round(blue * 255)))
    return tuple(colors)


def _one_per_segment(colors: tuple[RGB, ...]) -> tuple[tuple[RGB, tuple[int, ...]], ...]:
    """Each segment its own colour, grouping repeats as the app does."""
    groups: dict[RGB, list[int]] = {}
    for segment, color in enumerate(colors):
        groups.setdefault(color, []).append(segment)
    return tuple((color, tuple(segments)) for color, segments in groups.items())


_RED, _ORANGE, _AMBER = (255, 20, 0), (255, 90, 0), (255, 170, 20)
_WARM_WHITE = (255, 190, 120)

# App effect codes for the patterns. Like the scene codes, never renumber one:
# saved presets, scenes and the local API store this byte.
# Speeds chosen by eye on a real H617A (0 holds still, 100 is the fastest the
# strip goes): running patterns at 50, sparkles at 45, blends at 50. Faster ones
# read as hurried and flickery on the strip.
RUN_SPEED = 50
SPARKLE_SPEED = 45
BLEND_SPEED = 50

PATTERN_PRESETS: tuple[tuple[int, str, DiyPattern], ...] = (
    (0xE2, "govee_pattern_rainbow_run",
     DiyPattern("clockwise", RUN_SPEED, _one_per_segment(_spectrum(SEGMENTS)))),
    (0xE3, "govee_pattern_rainbow_glow",
     DiyPattern("gradient", BLEND_SPEED, _one_per_segment(_spectrum(5) * 3))),
    (0xE4, "govee_pattern_comet",
     DiyPattern("clockwise", RUN_SPEED, (
         _each((255, 255, 255), 4), _each((120, 200, 255), 3), _each((40, 110, 255), 2),
         _each((10, 40, 160), 1), _each((2, 10, 60), 0),
     ))),
    (0xE5, "govee_pattern_embers",
     DiyPattern("twinkle", SPARKLE_SPEED, (
         _each(_RED, 0, 3, 6, 9, 12), _each(_ORANGE, 1, 4, 7, 10, 13), _each(_AMBER, 2, 5, 8, 11, 14),
     ))),
    (0xE6, "govee_pattern_ocean",
     DiyPattern("gradient", BLEND_SPEED, (
         _each((0, 40, 160), 0, 1, 2, 9, 10, 11), _each((0, 150, 200), 3, 4, 12, 13),
         _each((60, 220, 230), 5, 6, 14), _each((0, 90, 255), 7, 8),
     ))),
    (0xE7, "govee_pattern_aurora",
     DiyPattern("gradient", BLEND_SPEED, (
         _each((0, 200, 120), 0, 1, 2, 3), _each((0, 220, 200), 4, 5, 6),
         _each((40, 90, 255), 7, 8, 9, 10), _each((150, 40, 220), 11, 12, 13, 14),
     ))),
    (0xE8, "govee_pattern_starlight",
     DiyPattern("twinkle", SPARKLE_SPEED, (_each(_WARM_WHITE, 1, 4, 7, 10, 13),), (0, 10, 60), 25)),
    (0xE9, "govee_pattern_police",
     DiyPattern("clockwise", RUN_SPEED, (_each((255, 0, 0), 0, 1, 2, 3, 4, 5, 6), _each((0, 30, 255), 8, 9, 10, 11, 12, 13, 14)))),
    (0xEA, "govee_pattern_festive",
     DiyPattern("clockwise", RUN_SPEED, (
         _each((255, 0, 0), 0, 1, 6, 7, 12, 13), _each((0, 200, 40), 2, 3, 8, 9, 14), _each(_WARM_WHITE, 4, 5, 10, 11),
     ))),
    (0xEB, "govee_pattern_candy",
     DiyPattern("gradient", BLEND_SPEED, (
         _each((255, 90, 170), 0, 1, 2, 9, 10, 11), _each((120, 255, 200), 3, 4, 5, 12, 13, 14),
         _each((180, 130, 255), 6, 7, 8),
     ))),
    (0xEC, "govee_pattern_neon",
     DiyPattern("counter_clockwise", RUN_SPEED, (
         _each((255, 0, 200), 0, 1, 2, 6, 7, 8, 12, 13, 14), _each((0, 230, 255), 3, 4, 5, 9, 10, 11),
     ))),
    (0xED, "govee_pattern_lava",
     DiyPattern("breathe", 35, (_each((220, 20, 0), 0, 1, 2, 3, 4, 10, 11, 12, 13, 14), _each(_ORANGE, 5, 6, 7, 8, 9)))),
    (0xEE, "govee_pattern_sunset",
     DiyPattern("gradient", BLEND_SPEED, (
         _each((255, 120, 0), 0, 1, 2, 3), _each((255, 50, 60), 4, 5, 6, 7),
         _each((200, 30, 140), 8, 9, 10, 11), _each((90, 20, 160), 12, 13, 14),
     ))),
    (0xEF, "govee_pattern_halloween",
     DiyPattern("twinkle", SPARKLE_SPEED, (_each((255, 80, 0), 0, 2, 4, 6, 8, 10, 12, 14), _each((120, 0, 200), 1, 3, 5, 7, 9, 11, 13)))),
)
