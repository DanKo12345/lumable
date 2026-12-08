from __future__ import annotations

import math

RGB = tuple[int, int, int]

# App-driven animations stream their colour through ColorStreamEngine, so they
# work on any controller regardless of which effects its firmware supports.
#
# ``phase`` is in cycles and is NOT wrapped by the caller: it keeps growing, so
# effects built on noise (candle, storm, twinkle, fireplace, disco) never repeat
# themselves. Periodic effects simply take it modulo one.
EFFECT_KEYS: tuple[str, ...] = (
    "breathing", "duo_breathe", "heartbeat", "candle", "fireplace", "storm", "gradient", "lava",
    "aurora", "ocean", "sunset", "rainbow", "hue_drift", "twinkle", "disco", "strobe", "police",
)

# The speed slider maps onto this range of cycles per second.
MIN_CYCLES_PER_SECOND = 0.05
MAX_CYCLES_PER_SECOND = 0.7
# Flashing effects stay at or below three flashes a second at any speed: the
# common threshold above which flashing light can trigger seizures.
MAX_FLASHES_PER_SECOND = 3.0
FLASHES_PER_CYCLE = 4  # 4 x 0.7 cycles/s = 2.8 flashes/s at full speed

_GRADIENT_PALETTE: tuple[RGB, ...] = ((255, 80, 70), (180, 90, 255), (60, 190, 255))
_LAVA_PALETTE: tuple[RGB, ...] = ((190, 20, 10), (255, 95, 0), (210, 30, 120), (120, 0, 40))
_AURORA_PALETTE: tuple[RGB, ...] = ((0, 130, 95), (0, 190, 150), (40, 95, 225), (130, 40, 205))
_OCEAN_PALETTE: tuple[RGB, ...] = ((0, 70, 150), (0, 140, 190), (0, 200, 205), (25, 100, 210))
_SUNSET_PALETTE: tuple[RGB, ...] = ((255, 70, 20), (255, 130, 40), (235, 45, 120), (120, 25, 95))


def _clamp8(value: float) -> int:
    return max(0, min(255, round(value)))


# ── light ───────────────────────────────────────────────────────────────
# A strip's PWM output is linear in the value it is sent, while the eye is not:
# half the value looks far brighter than half as bright. Dimming therefore goes
# through a perceptual curve.
#
# Colours are mixed as the LEDs mix them, linearly, but with the brightest
# channel kept where the two ends put it. A plain mix of red and blue is a
# half-power (128, 0, 128): a dull, dimmer violet in the middle of every
# crossfade. Kept at full strength it is a vivid magenta, as in a hue wheel.
_PERCEPTUAL_GAMMA = 2.2


def dim(color: RGB, perceived: float) -> RGB:
    """``color`` at ``perceived`` brightness (0..1, as the eye sees it)."""
    level = max(0.0, min(1.0, perceived)) ** _PERCEPTUAL_GAMMA
    return (_clamp8(color[0] * level), _clamp8(color[1] * level), _clamp8(color[2] * level))


def blend(a: RGB, b: RGB, t: float) -> RGB:
    """Crossfade from ``a`` to ``b`` without the dull dip in the middle."""
    if t <= 0.0:
        return a
    if t >= 1.0:
        return b
    mixed = [x + (y - x) * t for x, y in zip(a, b, strict=True)]
    peak = max(mixed)
    target = max(a) + (max(b) - max(a)) * t
    scale = target / peak if peak > 0 else 0.0
    return (_clamp8(mixed[0] * scale), _clamp8(mixed[1] * scale), _clamp8(mixed[2] * scale))


def _ease(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


# ── noise: deterministic, so tests and machines agree ──────────────────
def _hash(n: float) -> float:
    value = math.sin(n * 12.9898 + 78.233) * 43758.5453
    return value - math.floor(value)


def noise(t: float) -> float:
    """Smooth value noise in [0, 1) that never repeats along ``t``."""
    base = math.floor(t)
    return _hash(base) + (_hash(base + 1.0) - _hash(base)) * _ease(t - base)


def _pulse(t: float, center: float, width: float) -> float:
    x = (t - center) / width
    return math.exp(-x * x)


def _hsv_to_rgb(hue: float, saturation: float, value: float) -> RGB:
    """hue/saturation/value in 0..1 -> RGB. Small, dependency-free."""
    hue = hue % 1.0
    sector = int(hue * 6) % 6
    frac = hue * 6 - int(hue * 6)
    p = value * (1.0 - saturation)
    q = value * (1.0 - frac * saturation)
    t = value * (1.0 - (1.0 - frac) * saturation)
    r, g, b = (
        (value, t, p),
        (q, value, p),
        (p, value, t),
        (p, q, value),
        (t, p, value),
        (value, p, q),
    )[sector]
    return (_clamp8(r * 255), _clamp8(g * 255), _clamp8(b * 255))


def _rgb_to_hsv(color: RGB) -> tuple[float, float, float]:
    import colorsys

    return colorsys.rgb_to_hsv(color[0] / 255.0, color[1] / 255.0, color[2] / 255.0)


# ── the effects ─────────────────────────────────────────────────────────
def breathing(phase: float, base: RGB) -> RGB:
    """The base colour breathes in and out, evenly as the eye sees it, with a
    short rest at the bottom of each breath."""
    cycle = phase % 1.0
    swell = 0.5 - 0.5 * math.cos(cycle * 2.0 * math.pi)
    perceived = 0.12 + 0.88 * swell ** 1.3
    return base if cycle == 0.5 else dim(base, perceived)


def duo_breathe(phase: float, base: RGB) -> RGB:
    """Breathes the base colour, then its complement, alternating."""
    cycle = phase % 1.0
    hue, saturation, value = _rgb_to_hsv(base)
    partner = _hsv_to_rgb(hue + 0.5, max(saturation, 0.6), max(value, 0.6))
    color = base if cycle < 0.5 else partner
    swell = 0.5 - 0.5 * math.cos((cycle * 2.0 % 1.0) * 2.0 * math.pi)
    return dim(color, 0.08 + 0.92 * swell)


def rainbow(phase: float) -> RGB:
    """Smoothly cycle the full hue wheel, fully saturated."""
    return _hsv_to_rgb(phase % 1.0, 1.0, 1.0)


def hue_drift(phase: float, base: RGB) -> RGB:
    """Wanders slowly around the base colour's hue, never far from it."""
    hue, saturation, value = _rgb_to_hsv(base)
    offset = 0.09 * math.sin(phase * 2.0 * math.pi) + 0.04 * math.sin(phase * 2.0 * math.pi * 2.3 + 1.1)
    return _hsv_to_rgb(hue + offset, max(saturation, 0.55), max(value, 0.5))


def candle(phase: float, base: RGB = (255, 120, 30)) -> RGB:
    """A flame: uneven flicker that never settles into a loop, and now and then
    a draught that makes it gutter for a moment."""
    t = phase * 6.0
    flicker = 0.62 + 0.24 * (noise(t) - 0.5) * 2.0 + 0.10 * (noise(t * 3.7 + 9.0) - 0.5) * 2.0
    draught = noise(phase * 0.9 + 40.0)
    if draught > 0.82:
        flicker *= 1.0 - (draught - 0.82) * 2.5
    flicker = max(0.2, min(1.0, flicker))
    color = blend((255, 70, 10), base, flicker)
    return dim(color, flicker)


def fireplace(phase: float) -> RGB:
    """Burning logs: deep red embers under brighter, slower orange flames."""
    t = phase * 3.0
    flame = noise(t) * 0.7 + noise(t * 2.9 + 17.0) * 0.3
    color = blend((150, 12, 0), (255, 120, 15), flame)
    return dim(color, 0.45 + 0.55 * flame)


def gradient(phase: float, palette: tuple[RGB, ...] | None = None) -> RGB:
    """Drift through a colour palette, easing into and out of each colour."""
    palette = palette or _GRADIENT_PALETTE
    count = len(palette)
    position = (phase % 1.0) * count
    index = int(position) % count
    frac = position - int(position)
    return blend(palette[index], palette[(index + 1) % count], _ease(frac))


def heartbeat(phase: float, base: RGB) -> RGB:
    """A double "lub-dub" pulse of the base colour, then a rest — like a pulse."""
    cycle = phase % 1.0
    beat = min(1.0, _pulse(cycle, 0.07, 0.05) + 0.75 * _pulse(cycle, 0.24, 0.05))
    return dim(base, 0.22 + 0.78 * beat)


def storm(phase: float) -> RGB:
    """A dark sky with drifting cloud and lightning at uneven moments: every
    cycle has a strike, sometimes a second, never at the same place twice."""
    sky = dim((45, 65, 120), 0.25 + 0.15 * noise(phase * 2.0))
    flash = 0.0
    cycle = math.floor(phase)
    for unit in (cycle - 1, cycle, cycle + 1):
        strike = unit + 0.1 + 0.75 * _hash(unit * 3.1)
        flash = max(flash, _pulse(phase, strike, 0.012), 0.6 * _pulse(phase, strike + 0.05, 0.01))
        if _hash(unit * 7.7) > 0.5:
            second = unit + 0.1 + 0.75 * _hash(unit * 5.3 + 2.0)
            flash = max(flash, 0.8 * _pulse(phase, second, 0.012))
    return blend(sky, (230, 236, 255), min(1.0, flash))


def lava(phase: float) -> RGB:
    """Slow morph through warm reds, oranges and magentas."""
    return gradient(phase, _LAVA_PALETTE)


def aurora(phase: float) -> RGB:
    """Slow morph through cool teals, greens and violets (northern lights)."""
    return gradient(phase, _AURORA_PALETTE)


def ocean(phase: float) -> RGB:
    """Calm drift through deep blues, teals and cyan (like water)."""
    return gradient(phase, _OCEAN_PALETTE)


def sunset(phase: float) -> RGB:
    """Warm drift through oranges, pinks and dusk purple."""
    return gradient(phase, _SUNSET_PALETTE)


def twinkle(phase: float, base: RGB) -> RGB:
    """The base colour glows low, lit by sparkles at uneven moments."""
    sparkle = 0.0
    cycle = math.floor(phase)
    for unit in (cycle - 1, cycle, cycle + 1):
        for index in range(3):
            moment = unit + _hash(unit * 4.3 + index * 1.9)
            sparkle = max(sparkle, _pulse(phase, moment, 0.025) * (0.7 + 0.3 * _hash(unit + index * 8.1)))
    return dim(base, 0.4 + 0.6 * sparkle)


def disco(phase: float) -> RGB:
    """Jumps between bright, far-apart colours, a few times each cycle."""
    step = math.floor(phase * FLASHES_PER_CYCLE)
    return _hsv_to_rgb(_hash(step * 2.7) * 0.999 + step * 0.381966, 1.0, 1.0)


def strobe(phase: float, base: RGB) -> RGB:
    """Hard strobe of the base colour, held to a safe flash rate."""
    on = (phase * FLASHES_PER_CYCLE) % 1.0 < 0.35
    return base if on else dim(base, 0.2)


def police(phase: float) -> RGB:
    """Red double flash, then blue, held to a safe flash rate."""
    cycle = phase % 1.0
    color = (255, 0, 0) if cycle < 0.5 else (0, 40, 255)
    on = (cycle * FLASHES_PER_CYCLE) % 1.0 < 0.4
    return color if on else dim(color, 0.18)


def render(effect: str, phase: float, base: RGB) -> RGB:
    """Return the colour for ``effect`` at ``phase`` (cycles, unbounded).

    ``base`` is the current strip colour, used by effects that tint it.
    Unknown keys fall back to the base colour.
    """
    with_base = {
        "breathing": breathing, "duo_breathe": duo_breathe, "heartbeat": heartbeat, "hue_drift": hue_drift,
        "twinkle": twinkle, "strobe": strobe,
    }
    if effect in with_base:
        return with_base[effect](phase, base)
    alone = {
        "rainbow": rainbow, "candle": candle, "fireplace": fireplace, "storm": storm, "gradient": gradient,
        "lava": lava, "aurora": aurora, "ocean": ocean, "sunset": sunset, "disco": disco, "police": police,
    }
    if effect in alone:
        return alone[effect](phase)
    return base
