from __future__ import annotations

from app.diy_effects import (
    DiyEffect,
    DiyStep,
    color_at,
    duration_scale,
    frames,
    timeline_boundaries,
    timeline_stops,
    total_duration_ms,
)

RED = (255, 0, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)


def _two_step_fade() -> DiyEffect:
    # red held 100ms, then fade to blue over 100ms and hold 100ms.
    return DiyEffect(
        steps=(
            DiyStep(RED, transition_ms=0, hold_ms=100),
            DiyStep(BLUE, transition_ms=100, hold_ms=100),
        ),
        speed=50,
    )


def test_total_duration() -> None:
    assert total_duration_ms(_two_step_fade()) == 300


def test_timeline_widths_follow_the_real_step_durations() -> None:
    effect = DiyEffect(
        steps=(
            DiyStep(RED, transition_ms=0, hold_ms=1000),
            DiyStep(BLUE, transition_ms=0, hold_ms=3000),
        )
    )

    assert timeline_boundaries(effect) == (0.25,)
    assert timeline_stops(effect) == (
        (0.0, RED),
        (0.25, RED),
        (0.25, BLUE),
        (1.0, BLUE),
    )


def test_timeline_shows_the_transition_span_instead_of_an_equal_colour_split() -> None:
    stops = timeline_stops(_two_step_fade())

    assert stops == (
        (0.0, RED),
        (1 / 3, RED),
        (1 / 3, RED),
        (2 / 3, BLUE),
        (1.0, BLUE),
    )


def test_hold_returns_step_colour() -> None:
    effect = _two_step_fade()
    assert color_at(effect, 0) == RED       # start of red hold
    assert color_at(effect, 50) == RED      # mid red hold
    assert color_at(effect, 250) == BLUE    # inside blue hold


def test_a_fade_keeps_its_light_in_the_middle() -> None:
    effect = _two_step_fade()
    # blue step transition runs t in [100,200): midpoint at t=150 → halfway red→blue.
    # A plain mix is a dull half-power (128, 0, 128); the fade stays a full magenta.
    assert color_at(effect, 150) == (255, 0, 255)


def test_loops() -> None:
    effect = _two_step_fade()
    total = total_duration_ms(effect)
    for t in (0, 37, 150, 299):
        assert color_at(effect, t) == color_at(effect, t + total)


def test_cut_transition_is_instant() -> None:
    effect = DiyEffect(
        steps=(
            DiyStep(RED, transition_ms=0, hold_ms=100),
            DiyStep(GREEN, transition_ms=0, hold_ms=100),
        ),
        speed=50,
    )
    assert color_at(effect, 100) == GREEN  # first instant of the green segment


def test_first_step_fades_from_last_on_loop() -> None:
    # First step has a transition, so it should fade in from the last step's colour.
    effect = DiyEffect(
        steps=(
            DiyStep(BLUE, transition_ms=100, hold_ms=0),
            DiyStep(RED, transition_ms=0, hold_ms=100),
        ),
        speed=50,
    )
    # at t=50, halfway through blue's fade-in from red (the last colour)
    assert color_at(effect, 50) == (255, 0, 255)


def test_duration_scale_monotonic() -> None:
    assert duration_scale(0) > duration_scale(50) > duration_scale(100)
    assert duration_scale(100) < 1.0 < duration_scale(0)


def test_frames_nonempty_and_sane() -> None:
    result = frames(_two_step_fade(), interval_ms=50)
    assert len(result) >= 2
    assert all(0 <= c <= 255 for frame in result for c in frame)


def test_motion_none_leaves_colour_steady() -> None:
    # Default motion is "none": colour is identical across the whole hold.
    effect = DiyEffect(steps=(DiyStep(RED, 0, 1500), DiyStep(BLUE, 0, 100)))
    assert color_at(effect, 0) == RED
    assert color_at(effect, 700) == RED


def test_breathe_motion_dims_then_peaks() -> None:
    effect = DiyEffect(
        steps=(DiyStep(RED, 0, 1500, motion="breathe"), DiyStep(BLUE, 0, 100)),
    )
    # A breath starts at its fullest, so a cut lands on the colour itself
    # instead of dropping to near-black, then breathes out and back.
    peak = color_at(effect, 0)
    dim = color_at(effect, 750)     # half a 1500ms motion cycle -> trough
    assert peak == RED              # peak returns the base colour unchanged
    assert dim[0] < peak[0] // 4
    assert color_at(effect, 1499)[0] > 200
    assert all(0 <= c <= 255 for c in dim)


def test_strobe_motion_blinks_off() -> None:
    effect = DiyEffect(
        steps=(DiyStep(GREEN, 0, 1500, motion="strobe"), DiyStep(BLUE, 0, 100)),
    )
    levels = [max(color_at(effect, t)) for t in range(0, 1500, 20)]
    assert min(levels) <= 30       # blinks nearly off part of the cycle
    assert max(levels) >= 200      # and fully on the rest


def test_flicker_varies_brightness_without_changing_the_base_hue() -> None:
    effect = DiyEffect(
        steps=(DiyStep((120, 60, 30), 0, 1500, motion="flicker"), DiyStep(BLUE, 0, 100)),
    )
    samples = [color_at(effect, t) for t in range(0, 1500, 100)]
    assert len(set(samples)) > 3
    for red, green, blue in samples:
        levels = (red / 120, green / 60, blue / 30)
        assert max(levels) - min(levels) < 0.04


def test_fade_motions_use_the_whole_step_instead_of_repeating_a_short_cycle() -> None:
    fade_in = DiyEffect(steps=(DiyStep(RED, 0, 2000, motion="fade_in"), DiyStep(BLUE, 0, 100)))
    fade_out = DiyEffect(steps=(DiyStep(RED, 0, 2000, motion="fade_out"), DiyStep(BLUE, 0, 100)))

    assert color_at(fade_in, 0)[0] < color_at(fade_in, 1000)[0] < color_at(fade_in, 1999)[0]
    assert color_at(fade_out, 0)[0] > color_at(fade_out, 1000)[0] > color_at(fade_out, 1999)[0]


def test_unknown_motion_is_safe() -> None:
    effect = DiyEffect(steps=(DiyStep(RED, 0, 100, motion="bogus"), DiyStep(BLUE, 0, 100)))
    assert color_at(effect, 0) == RED


def test_empty_effect_is_safe() -> None:
    assert color_at(DiyEffect(steps=()), 0) == (0, 0, 0)
    assert frames(DiyEffect(steps=()), 50) == [(0, 0, 0)]
