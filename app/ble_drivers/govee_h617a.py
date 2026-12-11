from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from functools import reduce
from operator import xor
from typing import Any

from bleak.backends.characteristic import BleakGATTCharacteristic

from app.ble_drivers.base import (
    DeviceState,
    EffectAnimation,
    EffectPreset,
    EffectSequence,
    LedBleDriver,
    clamp,
    normalize_uuid,
)
from app.ble_drivers.govee_h617a_diy import PATTERN_PRESETS, UPLOAD_INTERVAL_SECONDS, pattern_frames
from app.ble_drivers.govee_h617a_scenes import SCENE_RECORDINGS
from app.software_effects import rainbow

GOVEE_CONTROL_UUID = "00010203-0405-0607-0809-0a0b0c0d2b11"
# The strip answers questions on this one (the control one only echoes commands).
GOVEE_ANSWER_UUID = "00010203-0405-0607-0809-0a0b0c0d2b10"
_H617A_NAME = re.compile(r"govee[_ -]h617a(?:[_ -][a-z0-9]+)?", re.IGNORECASE)
_SCENE_PACKET_HEX_LENGTH = 40
_SCENE_PACKET_INTERVAL_SECONDS = 0.05
H617A_SEGMENT_COUNT = 15
# Fifteen segments do not halve: the first zone is segments 1-7 and the second
# 8-15, so the second half of the strip is one segment (about 7%) longer.
_ALL_SEGMENTS = (1 << H617A_SEGMENT_COUNT) - 1
_FIRST_HALF = (1 << (H617A_SEGMENT_COUNT // 2)) - 1
_SECOND_HALF = _ALL_SEGMENTS ^ _FIRST_HALF


def _scene_sequence(recording: str) -> EffectSequence:
    frames = tuple(
        bytes.fromhex(recording[offset : offset + _SCENE_PACKET_HEX_LENGTH])
        for offset in range(0, len(recording), _SCENE_PACKET_HEX_LENGTH)
    )
    return EffectSequence(frames, _SCENE_PACKET_INTERVAL_SECONDS)


_SCENE_SEQUENCES = {code: _scene_sequence(recording) for code, _, recording in SCENE_RECORDINGS}
# LumaBLE's own DIY patterns, uploaded the same way and run by the strip.
_SCENE_SEQUENCES.update(
    (code, EffectSequence(pattern_frames(pattern), UPLOAD_INTERVAL_SECONDS)) for code, _, pattern in PATTERN_PRESETS
)


# The whole strip changing colour together, slowly round the hue wheel. Every
# effect the strip runs itself moves along it in segments, so this one is played
# by the app, colour by colour (the rate LumaBLE streams at).
SMOOTH_RAINBOW_CODE = 0xF0
SMOOTH_RAINBOW_CYCLE_SECONDS = 12.0
_ANIMATIONS = {
    SMOOTH_RAINBOW_CODE: EffectAnimation(lambda seconds: rainbow(seconds / SMOOTH_RAINBOW_CYCLE_SECONDS), 0.07),
}


def _command(code: int, *data: int, frame_type: int = 0x33) -> bytes:
    frame = bytes((frame_type, code, *data)).ljust(19, b"\x00")
    return frame + bytes((reduce(xor, frame),))


# The power-state query. It changes nothing on the strip, which answers it, and
# it is what the Govee app sends to hold the link: an H617A closes one that
# carries nothing for ten seconds (measured: 10.1 s, twice).
_POWER_QUERY = _command(0x01, frame_type=0xAA)

# Questions the strip answers on GOVEE_ANSWER_UUID, each with a frame of the same
# shape (0xAA, the same code, data). Read on the real strip, 2026-11-24:
#   aa 01 <0|1>               power
#   aa 04 <1..100>            brightness, percent
#   aa 05 15                  showing colours (whole strip or segments)
#   aa 05 04 <id lo> <id hi>  running the scene the app starts with 33 05 04 <id>
#   aa a5 <n> 3 x (bright, r, g, b)  segments 3n-2..3n, for n = 1..5
_SEGMENTS_PER_ANSWER = 3
_SEGMENT_ANSWERS = H617A_SEGMENT_COUNT // _SEGMENTS_PER_ANSWER
_STATE_QUERIES = (
    _POWER_QUERY,
    _command(0x04, frame_type=0xAA),
    _command(0x05, frame_type=0xAA),
    *(_command(0xA5, index, frame_type=0xAA) for index in range(1, _SEGMENT_ANSWERS + 1)),
)
_COLOUR_MODE = 0x15
_SCENE_MODE = 0x04


def _scene_activation(code: int) -> tuple[int, int] | None:
    """The scene id a recorded scene starts with its last frame, 33 05 04 <id>."""
    frames = _SCENE_SEQUENCES[code].frames
    last = frames[-1]
    if last[:3] != bytes((0x33, 0x05, _SCENE_MODE)):
        return None
    return last[3], last[4]


_SCENE_BY_ACTIVATION = {
    activation: code
    for code, _key, _recording in SCENE_RECORDINGS
    if (activation := _scene_activation(code)) is not None
}


class GoveeH617ADriver(LedBleDriver):
    id = "govee_h617a"
    display_name = "Govee H617A"
    protocol_notes = "H617A only; whole-strip RGB and a captured scene catalog over Bluetooth."
    known_write_uuids = frozenset({GOVEE_CONTROL_UUID})
    allow_protocol_guess = False
    minimum_brightness_percent = 1
    # The Govee app's own cadence; a fifth of the strip's idle limit.
    keepalive_interval_seconds = 2.0
    # The captured scenes keep their places: the Free tier offers the first few
    # effects of this list, and LumaBLE's own effects are added after them.
    effects = (
        EffectPreset("static_color", 0),
        *(EffectPreset(key, code) for code, key, _ in SCENE_RECORDINGS),
        EffectPreset("govee_smooth_rainbow", SMOOTH_RAINBOW_CODE),
        *(EffectPreset(key, code) for code, key, _ in PATTERN_PRESETS),
    )

    def matches_scan(self, name: str, service_uuids: Iterable[str]) -> bool:
        # Govee models share the control UUID, but not all use these packets.
        return _H617A_NAME.fullmatch((name or "").strip()) is not None

    def matches_services(self, name: str, services: Iterable[Any]) -> bool:
        return self.matches_scan(name, ()) and self.pick_write_characteristic(services) is not None

    def pick_write_characteristic(self, services: Iterable[Any]) -> BleakGATTCharacteristic | None:
        for service in services:
            for characteristic in service.characteristics:
                if normalize_uuid(characteristic.uuid) != GOVEE_CONTROL_UUID:
                    continue
                if any(prop.lower() == "write-without-response" for prop in characteristic.properties):
                    return characteristic
        return None

    def collect_write_characteristics(self, services: Iterable[Any]) -> list[BleakGATTCharacteristic]:
        characteristic = self.pick_write_characteristic(services)
        return [characteristic] if characteristic is not None else []

    def keepalive_payload(self) -> bytes:
        return _POWER_QUERY

    def power_payloads(self, enabled: bool) -> list[bytes]:
        return [_command(0x01, int(enabled))]

    def brightness_payloads(self, value_percent: int) -> list[bytes]:
        # This model uses 1-100, with off as a separate power command.
        return [_command(0x04, clamp(value_percent, self.minimum_brightness_percent, 100))]

    def color_payloads(self, red: int, green: int, blue: int) -> list[bytes]:
        return [self.segment_color_payload(red, green, blue, _ALL_SEGMENTS)]

    def segment_color_payload(self, red: int, green: int, blue: int, segment_mask: int) -> bytes:
        if not 1 <= segment_mask <= _ALL_SEGMENTS:
            raise ValueError("H617A segment mask must select at least one of 15 segments")
        rgb = (clamp(channel, 0, 255) for channel in (red, green, blue))
        return _command(0x05, 0x15, 0x01, *rgb, 0, 0, 0, 0, 0, *segment_mask.to_bytes(2, "little"))

    def screen_zone_payloads(self, first, second) -> tuple[bytes, bytes]:
        return self.segment_color_payload(*first, _FIRST_HALF), self.segment_color_payload(*second, _SECOND_HALF)

    def effect_sequence(self, code: int) -> EffectSequence | None:
        return _SCENE_SEQUENCES.get(code)

    def effect_animation(self, code: int) -> EffectAnimation | None:
        return _ANIMATIONS.get(code)

    state_notify_uuids = (GOVEE_ANSWER_UUID,)

    def state_query_payloads(self) -> list[bytes]:
        return list(_STATE_QUERIES)

    def read_state(self, frame: bytes, state: DeviceState) -> DeviceState | None:
        frame = bytes(frame)
        if len(frame) != 20 or frame[0] != 0xAA or reduce(xor, frame[:19]) != frame[19]:
            return None
        kind = frame[1]
        if kind == 0x01:
            return replace(state, power=bool(frame[2]))
        if kind == 0x04:
            return replace(state, brightness=clamp(frame[2], 0, 100))
        if kind == 0x05:
            if frame[2] == _COLOUR_MODE:
                return replace(state, effect_code=0)
            if frame[2] == _SCENE_MODE:
                return replace(state, effect_code=_SCENE_BY_ACTIVATION.get((frame[3], frame[4])))
            # A mode LumaBLE did not start and has no name for (music, DIY...).
            return replace(state, effect_code=None)
        if kind == 0xA5 and 1 <= frame[2] <= _SEGMENT_ANSWERS:
            segments = list(state.segment_colors or (None,) * H617A_SEGMENT_COUNT)
            levels = list(state.segment_brightness or (None,) * H617A_SEGMENT_COUNT)
            first = (frame[2] - 1) * _SEGMENTS_PER_ANSWER
            for offset in range(_SEGMENTS_PER_ANSWER):
                start = 3 + offset * 4
                levels[first + offset] = frame[start]
                segments[first + offset] = (frame[start + 1], frame[start + 2], frame[start + 3])
            colours = set(segments)
            whole = segments[0] if len(colours) == 1 and None not in colours else None
            return replace(state, segment_colors=tuple(segments), segment_brightness=tuple(levels), rgb=whole)
        return None

    def state_complete(self, state: DeviceState) -> bool:
        return (
            state.power is not None
            and state.brightness is not None
            and len(state.segment_colors) == H617A_SEGMENT_COUNT
            and None not in state.segment_colors
        )
