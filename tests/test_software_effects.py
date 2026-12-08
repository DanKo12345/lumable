from __future__ import annotations

from itertools import pairwise

import pytest

from app.software_effects import (
    EFFECT_KEYS,
    breathing,
    gradient,
    heartbeat,
    ocean,
    police,
    rainbow,
    render,
    storm,
    strobe,
    sunset,
    twinkle,
)


def test_heartbeat_beats_brighter_than_rest() -> None:
    base = (200, 100, 50)
    assert heartbeat(0.07, base)[0] > heartbeat(0.6, base)[0]
    assert all(0 <= c <= 255 for c in heartbeat(0.6, base))


def test_storm_is_mostly_dark_with_flashes() -> None:
    levels = [max(storm(i / 500.0)) for i in range(500)]
    assert min(levels) <= 10  # dark steel base most of the time
    assert max(levels) >= 120  # brief bright lightning flashes
    assert all(0 <= channel <= 255 for channel in storm(0.123))


def test_breathing_min_at_zero_max_at_half() -> None:
    base = (200, 100, 50)
    dim = breathing(0.0, base)
    bright = breathing(0.5, base)
    # phase 0 -> trough (~15%), phase 0.5 -> peak (100%).
    assert dim[0] < bright[0]
    assert bright == base  # peak returns the base colour unchanged
    assert all(0 <= c <= 255 for c in dim)


def test_rainbow_cycles_and_wraps() -> None:
    start = rainbow(0.0)
    assert start[0] > start[1] and start[0] > start[2]  # hue 0 -> red
    # Wraps cleanly: phase 1.0 == phase 0.0.
    assert rainbow(1.0) == start


def test_gradient_interpolates_and_clamps() -> None:
    palette = ((0, 0, 0), (255, 255, 255))
    assert gradient(0.0, palette) == (0, 0, 0)
    mid = gradient(0.25, palette)  # quarter into the 0->white leg
    assert all(0 <= c <= 255 for c in mid)
    # Loops back to the first colour.
    assert gradient(1.0, palette) == (0, 0, 0)


def test_ocean_and_sunset_stay_in_character() -> None:
    # Ocean drifts through cool blues/teals: blue channel leads across the cycle.
    assert all(ocean(i / 20.0)[2] >= ocean(i / 20.0)[0] for i in range(20))
    # Sunset is warm: red channel dominates blue across the cycle.
    assert all(sunset(i / 20.0)[0] >= sunset(i / 20.0)[2] for i in range(20))
    assert all(0 <= c <= 255 for c in ocean(0.4))
    assert all(0 <= c <= 255 for c in sunset(0.4))


def test_twinkle_mostly_dim_with_rare_flashes() -> None:
    base = (200, 180, 120)
    levels = [max(twinkle(i / 500.0, base)) for i in range(500)]
    assert min(levels) <= max(base) * 0.30  # sits dim most of the time
    assert max(levels) >= max(base) * 0.85  # brief bright sparkle


def test_strobe_blinks_hard_on_and_off() -> None:
    base = (120, 200, 60)
    assert strobe(0.0, base) == base  # on phase -> full base colour
    assert all(c <= 20 for c in strobe(0.1, base))  # off phase -> nearly black


def test_police_alternates_red_and_blue() -> None:
    # First half of the cycle is red-dominant, second half blue-dominant.
    reds = [police(0.02 + i * 0.001) for i in range(5)]
    blues = [police(0.52 + i * 0.001) for i in range(5)]
    assert any(c[0] > c[2] for c in reds)
    assert any(c[2] > c[0] for c in blues)
    assert all(0 <= ch <= 255 for c in reds + blues for ch in c)


def test_render_dispatch_and_fallback() -> None:
    base = (10, 20, 30)
    for key in EFFECT_KEYS:
        color = render(key, 0.3, base)
        assert all(0 <= c <= 255 for c in color)
    # Unknown effect -> base colour unchanged.
    assert render("nope", 0.3, base) == base


# ── 0.4.6: unbounded phase, perceptual light, safe flashing ────────────
from app.software_effects import (  # noqa: E402
    MAX_CYCLES_PER_SECOND,
    MAX_FLASHES_PER_SECOND,
    candle,
    disco,
    duo_breathe,
    fireplace,
    hue_drift,
)


def _luma(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def test_a_flame_does_not_repeat_itself_from_one_cycle_to_the_next() -> None:
    first = [candle(i / 50) for i in range(50)]
    second = [candle(1 + i / 50) for i in range(50)]
    assert first != second
    assert len(set(first + second)) > 40


def test_storms_and_sparkles_change_from_cycle_to_cycle_but_never_go_quiet() -> None:
    for effect in (storm, lambda phase: twinkle(phase, (200, 180, 120))):
        cycles = [[_luma(effect(cycle + i / 400)) for i in range(400)] for cycle in range(4)]
        assert len({tuple(levels) for levels in cycles}) == 4
        assert all(max(levels) > 2 * min(levels) + 30 for levels in cycles)


def _flashes_per_second(effect, seconds=6.0, fps=240):
    on = [_luma(effect(MAX_CYCLES_PER_SECOND * i / fps)) for i in range(int(seconds * fps))]
    threshold = (max(on) + min(on)) / 2
    rises = sum(1 for a, b in pairwise(on) if a < threshold <= b)
    return rises / seconds


def test_flashing_effects_stay_under_three_flashes_a_second_at_full_speed() -> None:
    for effect in (lambda p: strobe(p, (255, 255, 255)), police, disco):
        assert 0 < _flashes_per_second(effect) <= MAX_FLASHES_PER_SECOND


def test_a_crossfade_keeps_its_light_instead_of_sinking_in_the_middle() -> None:
    red, blue = (255, 0, 0), (0, 0, 255)
    middle = gradient(0.25, (red, blue))  # halfway from red to blue
    # A plain mix is a half-power (128, 0, 128); the strip should show the vivid
    # magenta between the two, as a hue wheel does.
    assert middle[0] >= 230 and middle[2] >= 230 and middle[1] == 0
    dark, light = (60, 0, 0), (0, 0, 240)
    assert max(gradient(0.25, (dark, light))) == round((60 + 240) / 2)  # the ends' strength, not more


def test_breathing_looks_even_rather_than_lingering_bright() -> None:
    base = (255, 255, 255)
    quarter = breathing(0.25, base)  # halfway up the breath
    # A linear ramp is at about 48% of the value here; a breath that is even to
    # the eye has only about a fifth of the power halfway up.
    assert max(quarter) < 255 * 0.3
    assert breathing(0.5, base) == base


def test_new_effects_follow_the_chosen_colour() -> None:
    import colorsys

    base = (30, 120, 255)
    base_hue = colorsys.rgb_to_hsv(*(c / 255 for c in base))[0]
    for i in range(40):
        hue = colorsys.rgb_to_hsv(*(c / 255 for c in hue_drift(i / 40, base)))[0]
        assert min(abs(hue - base_hue), 1 - abs(hue - base_hue)) < 0.15
    first, second = duo_breathe(0.25, base), duo_breathe(0.75, base)
    assert first[2] > first[0] and second[0] > second[2]  # blue, then its warm complement


def test_fireplace_stays_warm_and_moving() -> None:
    frames = [fireplace(i / 60) for i in range(60)]
    assert all(r > b for r, _g, b in frames)
    assert max(map(_luma, frames)) - min(map(_luma, frames)) > 20


def test_every_listed_effect_has_a_name_in_every_language() -> None:
    import json
    from pathlib import Path

    for language in ("en", "ru", "es", "zh"):
        text = Path(f"app/i18n/{language}.json").read_text(encoding="utf-8")
        json.loads(text)
        for key in EFFECT_KEYS:
            assert f'"software_fx.effect_{key}"' in text, (language, key)


def test_the_controller_hands_effects_an_unwrapped_phase(monkeypatch) -> None:
    from app import software_effect_controller as module

    seen = []
    monkeypatch.setattr(module, "render", lambda effect, phase, base: seen.append(phase) or base)
    controller = module.SoftwareEffectController.__new__(module.SoftwareEffectController)
    controller._effect, controller._speed, controller._phase = "candle", 1.0, 0.9
    controller._base_provider = None
    controller._elapsed = type("E", (), {"restart": lambda self: 300})()
    controller._engine = type("Engine", (), {"set_target": lambda self, *a: None})()
    controller.color_changed = type("S", (), {"emit": lambda self, *a: None})()
    controller._tick()
    assert seen == [pytest.approx(1.2)]
