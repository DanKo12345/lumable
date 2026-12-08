"""Each captured Govee scene is previewed with its own colours and motion."""

from __future__ import annotations

import pytest

from app.ble_drivers.govee_h617a_scenes import SCENE_RECORDINGS
from app.scene_looks import MOTIONS, color_at, look_for, scene_keys

PHASES = [index / 40 for index in range(40)]
POSITIONS = [index / 30 for index in range(31)]


def _luma(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def test_every_captured_scene_has_a_look_and_nothing_else_does():
    captured = {key for _code, key, _frames in SCENE_RECORDINGS}
    # Plus the one effect the app plays itself next to them.
    assert {f"govee_{key}" for key in scene_keys()} == captured | {"govee_smooth_rainbow"}
    assert look_for("fade_red") is None
    assert look_for("govee_not_a_scene") is None


@pytest.mark.parametrize("key", scene_keys())
def test_every_look_is_a_valid_moving_picture(key):
    look = look_for(f"govee_{key}")
    assert look.motion in MOTIONS
    assert len(look.palette) >= 2 and look.cycle_seconds > 0
    frames = [[color_at(look, phase, x) for x in POSITIONS] for phase in PHASES]
    assert all(0 <= channel <= 255 for frame in frames for rgb in frame for channel in rgb)
    # Every scene moves: a still preview would say nothing about the scene.
    assert len({tuple(frame) for frame in frames}) > len(PHASES) // 4


def test_a_drift_flows_along_the_strip():
    look = look_for("govee_rainbow")
    later = 0.05
    # What is at one place now is a little further along a moment later.
    now = [color_at(look, 0.3, x) for x in POSITIONS]
    shifted = [color_at(look, 0.3 + later, x + later / 0.8) for x in POSITIONS[:-2]]
    assert all(abs(_luma(a) - _luma(b)) < 12 for a, b in zip(now[:-2], shifted, strict=True))


def test_sunrise_starts_dark_and_reaches_full_daylight():
    look = look_for("govee_sunrise")
    dawn = _luma(color_at(look, 0.0, 0.5))
    day = _luma(color_at(look, 0.5, 0.5))
    assert dawn < 40 < 150 < day


def test_lightning_is_a_dark_sky_with_a_brief_strike():
    look = look_for("govee_lightning_a")
    levels = [_luma(color_at(look, phase / 200, 0.5)) for phase in range(200)]
    bright = [level for level in levels if level > 150]
    assert bright and len(bright) < len(levels) * 0.1
    assert sorted(levels)[len(levels) // 2] < 40


def test_a_starry_sky_is_mostly_dark_with_a_few_stars_at_any_moment():
    look = look_for("govee_starry_sky")
    for phase in (0.1, 0.4, 0.8):
        frame = [_luma(color_at(look, phase, x / 200)) for x in range(201)]
        lit = sum(level > 120 for level in frame)
        assert 0 < lit < len(frame) * 0.4


def test_a_meteor_trails_light_behind_its_head():
    look = look_for("govee_meteor_shower")
    for phase in PHASES:
        frame = [_luma(color_at(look, phase, x / 200)) for x in range(201)]
        head = max(range(201), key=frame.__getitem__)
        if frame[head] < 150 or not 20 < head < 180:
            continue
        # Light fades behind the head (towards where it came from) and ends at it.
        assert frame[head - 10] > frame[head + 10]
        return
    pytest.fail("no meteor crossed the middle of the strip")


def test_fire_flickers_unevenly_along_the_strip():
    look = look_for("govee_fire")
    frame = [color_at(look, 0.37, x) for x in POSITIONS]
    assert all(rgb[0] >= rgb[2] for rgb in frame)  # warm everywhere
    assert max(map(_luma, frame)) - min(map(_luma, frame)) > 40


def test_the_preview_paints_a_scene_in_its_own_colours():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from app.widgets.effect_preview_strip import EffectPreviewStrip

    QApplication.instance() or QApplication([])
    preview = EffectPreviewStrip()
    preview.resize(320, 54)

    def average(key):
        preview.set_effect(key, 0, reset_phase=True)
        preview._scene_phase = 0.37
        image = preview.grab().toImage()
        total = [0, 0, 0]
        samples = 0
        for x in range(20, 300, 7):
            color = image.pixelColor(x, 27)
            total[0] += color.red()
            total[1] += color.green()
            total[2] += color.blue()
            samples += 1
        return [channel / samples for channel in total]

    fire = average("govee_fire")
    sky = average("govee_starry_sky")
    assert fire[0] > fire[2] + 60
    assert sky[2] > sky[0] and sum(sky) < sum(fire)


def test_the_smooth_rainbow_preview_is_one_colour_along_the_whole_strip():
    look = look_for("govee_smooth_rainbow")
    for phase in PHASES:
        assert len({color_at(look, phase, x) for x in POSITIONS}) == 1
    assert len({color_at(look, phase, 0.5) for phase in PHASES}) > 10
