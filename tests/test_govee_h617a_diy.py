"""H617A DIY patterns: the upload framing and LumaBLE's own presets."""

from __future__ import annotations

import json
from functools import reduce
from operator import xor
from pathlib import Path

import pytest

from app.ble_drivers import DRIVERS
from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.ble_drivers.govee_h617a_diy import PATTERN_PRESETS, SEGMENTS, DiyPattern, pattern_frames
from app.ble_drivers.govee_h617a_scenes import SCENE_RECORDINGS
from app.scene_looks import color_at, look_for

# Produced by govee-h617a-ble's encoder (4279e64a54), which reproduces 31
# captured uploads from the Govee app byte for byte.
GOLDEN = [
    (
        DiyPattern("breathe", 50, (((255, 0, 0), (0,)),)),
        ["a3000102031432640101010101ff00000000001f", "a3ff00000000000000000000000000000000005c",
         "33050a200300000000000000000000000000001f"],
    ),
    (
        DiyPattern("clockwise", 100, tuple(((i * 17, 255 - i * 17, i * 9), (i,)) for i in range(15))),
        ["a3000105030964640101010f0100ff000001114d", "a301ee09010122dd12020133cc1b030144bb2496",
         "a302040155aa2d0501669936060177883f07017a", "a30388774808019966510901aa555a0a01bb44e9",
         "a3ff630b01cc336c0c01dd22750d01ee117e0ea2", "33050a200300000000000000000000000000001f"],
    ),
    (
        DiyPattern("twinkle", 30, (((255, 200, 120), (1, 4, 7, 10, 13)),), (0, 0, 40), 20),
        ["a3000102030f1e140000280105ffc878010407c7", "a3ff0a0d0000000000000000000000000000005b",
         "33050a200300000000000000000000000000001f"],
    ),
    (
        DiyPattern("gradient", 0, (((0, 255, 0), (14, 0)), ((0, 0, 255), (5,))), (1, 2, 3), 1),
        ["a300010203130001010203020200ff000e000141", "a3ff0000ff0500000000000000000000000000a6",
         "33050a200300000000000000000000000000001f"],
    ),
]


@pytest.mark.parametrize(("pattern", "expected"), GOLDEN)
def test_uploads_match_the_captured_framing_byte_for_byte(pattern, expected):
    assert [frame.hex() for frame in pattern_frames(pattern)] == expected


@pytest.mark.parametrize(
    "pattern",
    [
        DiyPattern("static", 50, (((255, 0, 0), (0,)),)),
        DiyPattern("breathe", 101, (((255, 0, 0), (0,)),)),
        DiyPattern("breathe", True, (((255, 0, 0), (0,)),)),
        DiyPattern("breathe", 50, (((255, 0, 0), (0,)),), (0, 0, 0), 0),
        DiyPattern("breathe", 50, (((256, 0, 0), (0,)),)),
        DiyPattern("breathe", 50, ()),
        DiyPattern("breathe", 50, (((0, 0, 255), (15,)),)),
        DiyPattern("breathe", 50, (((0, 0, 255), (3, 3)),)),
        DiyPattern("breathe", 50, (((0, 0, 255), (3,)), ((0, 255, 0), (3,)))),
        DiyPattern("breathe", 50, (((0, 0, 255), ()),)),
    ],
)
def test_a_pattern_the_strip_cannot_take_is_refused_before_anything_is_sent(pattern):
    with pytest.raises(ValueError):
        pattern_frames(pattern)


def test_every_preset_uploads_and_ends_by_switching_the_strip_to_it():
    for _code, key, pattern in PATTERN_PRESETS:
        frames = pattern_frames(pattern)
        assert all(len(frame) == 20 and reduce(xor, frame) == 0 for frame in frames), key
        assert frames[0][:3] == bytes.fromhex("a30001") and frames[0][3] == len(frames) - 1, key
        assert [frame[1] for frame in frames[:-1]] == [*range(len(frames) - 2), 0xFF], key
        assert frames[-1][:4] == bytes.fromhex("33050a20"), key


def test_presets_are_new_effects_of_the_h617a_with_their_own_codes():
    driver = GoveeH617ADriver()
    codes = [code for code, _key, _pattern in PATTERN_PRESETS]
    scene_codes = {code for code, _key, _frames in SCENE_RECORDINGS}
    assert len(set(codes)) == len(codes) and not set(codes) & scene_codes and 0 not in codes
    listed = {preset.code: preset.key for preset in driver.effects}
    for code, key, pattern in PATTERN_PRESETS:
        assert listed[code] == key
        assert driver.effect_sequence(code).frames == pattern_frames(pattern)
    for other in DRIVERS:
        if other.id != driver.id:
            assert all(other.effect_payload(code) is None and other.effect_sequence(code) is None for code in codes)


def test_every_preset_is_named_in_every_language():
    for language in ("en", "ru", "es", "zh"):
        strings = json.loads(Path(f"app/i18n/{language}.json").read_text(encoding="utf-8"))
        flat = json.dumps(strings, ensure_ascii=False)
        for _code, key, _pattern in PATTERN_PRESETS:
            assert f'"effect.{key}"' in flat, (language, key)


def test_a_preview_shows_the_painted_segments():
    for _code, key, pattern in PATTERN_PRESETS:
        look = look_for(key)
        assert look is not None, key
        assert look.palette == pattern.segment_colors()
    # A still moment of the comet: its white head is where it was painted.
    comet = look_for("govee_pattern_comet")
    head = (4 + 0.5) / SEGMENTS
    assert color_at(comet, 0.0, head) == (255, 255, 255)
    # A moment later the head has moved on, clockwise.
    assert color_at(comet, 1 / SEGMENTS, head) != (255, 255, 255)
    assert color_at(comet, 1 / SEGMENTS, head + 1 / SEGMENTS) == (255, 255, 255)


def test_preset_speeds_are_the_ones_picked_on_the_strip():
    # Chosen by eye on a real H617A: anything faster read as hurried there.
    picked = {"clockwise": 50, "counter_clockwise": 50, "twinkle": 45, "gradient": 50}
    for _code, key, pattern in PATTERN_PRESETS:
        if pattern.animation in picked:
            assert pattern.speed == picked[pattern.animation], key
        assert 0 < pattern.speed <= 50, key


def _strings(language):
    flat = {}
    stack = [json.loads(Path(f"app/i18n/{language}.json").read_text(encoding="utf-8"))]
    while stack:
        for name, value in stack.pop().items():
            if isinstance(value, dict):
                stack.append(value)
            else:
                flat[name] = value
    return flat


def test_the_two_rainbows_have_their_own_names_in_every_language():
    keys = ("effect.govee_rainbow", "effect.govee_smooth_rainbow",
            "effect.govee_pattern_rainbow_run", "effect.govee_pattern_rainbow_glow")
    for language in ("en", "ru", "es", "zh"):
        strings = _strings(language)
        assert len({strings[key] for key in keys}) == len(keys), language
    assert _strings("ru")["effect.govee_rainbow"] == "Радужная волна"
    assert _strings("ru")["effect.govee_smooth_rainbow"] == "Плавная радуга"
