"""How a DIY effect plays: transitions, the flash limit, and the playback clock."""

from __future__ import annotations

from itertools import pairwise

from PySide6.QtWidgets import QApplication

from app.diy_effect_controller import DiyEffectController, stream_smoothing
from app.diy_effects import (
    MIN_CHANGE_MS,
    DiyEffect,
    DiyStep,
    clean_transition,
    color_at,
    cycle_seconds,
    duration_scale,
    playback_scale,
    preview_stops,
    step_timing,
    timeline_stops,
)
from app.software_effects import MAX_FLASHES_PER_SECOND

RED = (255, 0, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)


def _effect(transition: str, colors, duration_ms: int = 1000, speed: int = 50, motion: str = "none") -> DiyEffect:
    steps = []
    for rgb in colors:
        fade, hold = step_timing(transition, duration_ms)
        steps.append(DiyStep(rgb, fade, hold, motion))
    return DiyEffect(tuple(steps), speed)


def _wall_samples(effect: DiyEffect, seconds: float, step_ms: float = 5.0):
    """The colour every ``step_ms`` of real time, speed applied."""
    scale = playback_scale(effect)
    count = int(seconds * 1000 / step_ms)
    return [color_at(effect, index * step_ms / scale) for index in range(count)]


def _changes(samples) -> int:
    return sum(1 for first, second in pairwise(samples) if first != second)


def test_each_transition_spends_the_step_its_own_way() -> None:
    assert step_timing("smooth", 1000) == (1000, 0)
    assert step_timing("fade_hold", 1000) == (400, 600)
    assert step_timing("cut", 1000) == (0, 1000)
    assert clean_transition("fade_hold") == "fade_hold"
    assert clean_transition("bogus") == clean_transition(None) == "smooth"


def test_fade_and_hold_rests_on_each_colour_after_fading_to_it() -> None:
    effect = _effect("fade_hold", (RED, BLUE))
    # Blue's step is 1000..2000 ms: a fade from red, then blue held.
    assert color_at(effect, 1200) not in (RED, BLUE)
    assert {color_at(effect, t) for t in range(1400, 2000, 50)} == {BLUE}
    # Smooth never rests: the colour is still moving late in the step.
    smooth = _effect("smooth", (RED, BLUE))
    assert color_at(smooth, 1700) != color_at(smooth, 1900)


def test_hard_cuts_stay_under_three_flashes_a_second_at_full_speed() -> None:
    effect = _effect("cut", (RED, BLUE), duration_ms=100, speed=100)
    samples = _wall_samples(effect, 4.0)
    assert _changes(samples) / 4.0 <= 2 * MAX_FLASHES_PER_SECOND
    assert playback_scale(effect) * 100 >= MIN_CHANGE_MS


def test_the_flash_limit_leaves_slow_effects_at_the_chosen_speed() -> None:
    effect = _effect("cut", (RED, BLUE), duration_ms=2000, speed=100)
    assert playback_scale(effect) == duration_scale(100)
    # Two red steps in a row are one red on the strip: 600 ms, long enough
    # at full speed although each step alone would not be.
    same = DiyEffect((DiyStep(RED, 0, 300), DiyStep(RED, 0, 300), DiyStep(BLUE, 0, 2000)), 100)
    assert 300 * duration_scale(100) < MIN_CHANGE_MS
    assert playback_scale(same) == duration_scale(100)
    # A single colour never changes at all.
    assert playback_scale(DiyEffect((DiyStep(RED, 0, 100), DiyStep(RED, 0, 100)), 100)) == duration_scale(100)


def test_a_strobe_step_flashes_no_more_than_three_times_a_second_at_full_speed() -> None:
    effect = DiyEffect((DiyStep(GREEN, 0, 10_000, "strobe"), DiyStep(BLUE, 0, 10_000)), 100)
    samples = _wall_samples(effect, 3.0)
    flashes = sum(1 for first, second in pairwise(samples) if max(first) < 128 <= max(second))
    assert 1 <= flashes / 3.0 <= MAX_FLASHES_PER_SECOND


def test_flicker_and_sparkles_do_not_repeat_from_loop_to_loop() -> None:
    for motion in ("flicker", "twinkle"):
        effect = DiyEffect((DiyStep((255, 140, 40), 0, 3000, motion), DiyStep(BLUE, 0, 3000)), 50)
        first = [color_at(effect, t) for t in range(0, 3000, 50)]
        second = [color_at(effect, 6000 + t) for t in range(0, 3000, 50)]
        assert first != second, motion
        assert len(set(first)) > 5, motion


def test_brightness_motions_dim_as_the_eye_sees_it() -> None:
    # Halfway through a fade-out the colour looks about half as bright, which
    # takes well under half the LED's power.
    effect = DiyEffect((DiyStep(RED, 0, 2000, "fade_out"), DiyStep(BLUE, 0, 100)))
    assert color_at(effect, 1000)[0] < 80


def test_the_preview_draws_fades_with_the_light_playback_keeps() -> None:
    effect = _effect("smooth", (RED, BLUE))
    stops = preview_stops(effect)
    positions = [position for position, _ in stops]
    assert positions == sorted(positions)
    assert stops[0] == timeline_stops(effect)[0] and stops[-1] == timeline_stops(effect)[-1]
    middle = min(stops, key=lambda stop: abs(stop[0] - 0.75))
    assert middle[1] == (255, 0, 255)


def test_cycle_length_is_what_the_strip_really_plays() -> None:
    effect = _effect("smooth", (RED, BLUE), duration_ms=1000, speed=50)
    assert abs(cycle_seconds(effect) - 2.4) < 1e-9
    fast_cuts = _effect("cut", (RED, BLUE), duration_ms=100, speed=100)
    assert cycle_seconds(fast_cuts) >= 2 * MIN_CHANGE_MS / 1000 - 1e-9


def test_cuts_and_strobes_reach_the_strip_without_easing() -> None:
    assert stream_smoothing(_effect("cut", (RED, BLUE))) == 1.0
    assert stream_smoothing(_effect("smooth", (RED, BLUE), motion="strobe")) == 1.0
    assert stream_smoothing(_effect("smooth", (RED, BLUE))) < 1.0
    assert stream_smoothing(_effect("fade_hold", (RED, BLUE))) < 1.0


def test_moving_the_speed_slider_keeps_the_effect_where_it_is() -> None:
    QApplication.instance() or QApplication([])
    controller = DiyEffectController()
    slow = _effect("smooth", (RED, BLUE, GREEN), speed=0)
    fast = _effect("smooth", (RED, BLUE, GREEN), speed=100)
    controller.configure(slow)
    controller._advance(slow, 1500)
    before = color_at(slow, controller._raw_ms)

    controller.configure(fast)
    assert color_at(fast, controller._raw_ms) == before
    position = controller._raw_ms
    controller._advance(fast, 100)
    assert abs((controller._raw_ms - position) - 100 / playback_scale(fast)) < 1e-9


def test_a_moving_step_neither_jumps_in_nor_out() -> None:
    # A breathing or fading step next to plain ones: with any fade the light
    # moves on smoothly across every step boundary, the loop's included.
    colors = ((255, 40, 40), (40, 90, 255), (40, 230, 120), (255, 200, 40))
    motions = ("breathe", "fade_out", "none", "fade_in")
    for transition in ("smooth", "fade_hold"):
        steps = []
        for rgb, motion in zip(colors, motions, strict=True):
            fade, hold = step_timing(transition, 1500)
            steps.append(DiyStep(rgb, fade, hold, motion))
        effect = DiyEffect(tuple(steps), 50)
        samples = [color_at(effect, t) for t in range(0, 6000 + 5, 5)]
        jump = max(max(abs(a - b) for a, b in zip(x, y, strict=True)) for x, y in pairwise(samples))
        assert jump <= 30, transition


def _painted_strip(effect: DiyEffect):
    from app.widgets.diy_preview_strip import DiyPreviewStrip

    QApplication.instance() or QApplication([])
    strip = DiyPreviewStrip()
    strip.resize(400, 48)
    strip.set_effect(effect)
    image = strip.grab().toImage()
    # The track runs from x=10 to x=390 along the middle of the strip.
    return lambda fraction: image.pixelColor(round(10 + 380 * fraction), 24)


def test_the_preview_paints_a_cut_as_a_hard_edge() -> None:
    pixel = _painted_strip(_effect("cut", (RED, BLUE)))
    before, after = pixel(0.48), pixel(0.52)
    assert before.red() > 200 and before.blue() < 50
    assert after.blue() > 200 and after.red() < 50


def test_the_preview_paints_a_fade_with_its_light_kept() -> None:
    pixel = _painted_strip(_effect("smooth", (RED, BLUE)))
    middle = pixel(0.75)  # halfway through the fade from red to blue
    assert middle.red() > 200 and middle.blue() > 200
