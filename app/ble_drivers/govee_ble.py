"""Govee H6xxx lights over Bluetooth, other than the H617A, which has a driver
of its own built on the real strip.

Experimental: written from the govee_ble_lights Home Assistant integration (MIT;
see THIRD_PARTY_NOTICES) and from what the H617A does, never run by LumaBLE on
one of these models. Whole-strip colour, brightness and power only.

Every frame is 20 bytes: 0x33, a command, its data, zeros, an XOR checksum.
  33 01 <0|1>                      power
  33 04 <level>                    brightness
  33 05 02 r g b                   colour, on models with one colour
  33 05 15 01 r g b 00*5 ff 7f     colour for every segment, on RGBIC models
Like the H617A they answer 0xAA questions, and close a link that stays idle.

Which colour frame a model takes matters: the H617A ignores 33 05 02 outright
(tried on the strip, 2026-11-25: it stayed blue, and still read back blue), so
an RGBIC model sent the one-colour frame would simply not change.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from functools import reduce
from operator import xor
from typing import Any

from bleak.backends.characteristic import BleakGATTCharacteristic

from app.ble_drivers.base import DeviceState, EffectPreset, LedBleDriver, clamp, normalize_uuid

GOVEE_CONTROL_UUID = "00010203-0405-0607-0809-0a0b0c0d2b11"
GOVEE_ANSWER_UUID = "00010203-0405-0607-0809-0a0b0c0d2b10"

# Govee lights advertise under the brand names Govee has sold them as.
_NAME = re.compile(r"(?:govee|ihoment|gbk|minger)[_ -](h6[0-9a-f]{3})(?:[_ -][0-9a-z]+)?", re.IGNORECASE)
# The H617A is not this driver's: app/ble_drivers/govee_h617a.py drives it.
_OWN_DRIVER = frozenset({"h617a"})
# Colour for each segment rather than for the whole light. Named in
# govee_ble_lights, plus the RGBIC series the H617A belongs to.
_SEGMENTED_MODELS = frozenset({"h6053", "h6072", "h6102", "h6199"})
_SEGMENTED_SERIES = re.compile(r"h61[7-9a-e][0-9a-f]")
_ALL_SEGMENTS = (0xFF, 0x7F)


def govee_model(name: str | None) -> str | None:
    """The model in an advertised name, lower case: "ihoment_H6159_1A2B" -> "h6159"."""
    match = _NAME.fullmatch((name or "").strip())
    return match.group(1).lower() if match else None


def _frame(*data: int, kind: int = 0x33) -> bytes:
    frame = bytes((kind, *data)).ljust(19, b"\x00")
    return frame + bytes((reduce(xor, frame),))


_POWER_QUERY = _frame(0x01, kind=0xAA)
_BRIGHTNESS_QUERY = _frame(0x04, kind=0xAA)


class GoveeBleDriver(LedBleDriver):
    id = "govee_ble"
    display_name = "Govee (Bluetooth)"
    protocol_notes = "Govee H6xxx lights other than the H617A; experimental: colour, brightness and power."
    known_write_uuids = frozenset({GOVEE_CONTROL_UUID})
    allow_protocol_guess = False
    experimental = True
    keepalive_interval_seconds = 2.0
    effects = (EffectPreset("static_color", 0),)
    state_notify_uuids = (GOVEE_ANSWER_UUID,)

    def __init__(self) -> None:
        self._model: str | None = None

    def configure_for_device(self, name: str | None) -> None:
        self._model = govee_model(name)

    @property
    def segmented(self) -> bool:
        model = self._model or ""
        return model in _SEGMENTED_MODELS or _SEGMENTED_SERIES.fullmatch(model) is not None

    @property
    def minimum_brightness_percent(self) -> int:  # type: ignore[override]
        return 1 if self.segmented else 0

    def matches_scan(self, name: str, service_uuids: Iterable[str]) -> bool:
        model = govee_model(name)
        return model is not None and model not in _OWN_DRIVER

    def matches_services(self, name: str, services: Iterable[Any]) -> bool:
        return self.matches_scan(name, ()) and self.pick_write_characteristic(services) is not None

    def pick_write_characteristic(self, services: Iterable[Any]) -> BleakGATTCharacteristic | None:
        for service in services:
            for characteristic in service.characteristics:
                if normalize_uuid(characteristic.uuid) == GOVEE_CONTROL_UUID and any(
                    prop.lower() == "write-without-response" for prop in characteristic.properties
                ):
                    return characteristic
        return None

    def collect_write_characteristics(self, services: Iterable[Any]) -> list[BleakGATTCharacteristic]:
        characteristic = self.pick_write_characteristic(services)
        return [characteristic] if characteristic is not None else []

    def keepalive_payload(self) -> bytes:
        return _POWER_QUERY

    def power_payloads(self, enabled: bool) -> list[bytes]:
        return [_frame(0x01, int(bool(enabled)))]

    def _level(self, percent: int) -> int:
        """RGBIC models take 1-100, as the H617A does; the older ones 0-255."""
        percent = clamp(percent, 0, 100)
        if self.segmented:
            return max(1, percent)
        return round(percent * 255 / 100)

    def _percent(self, level: int) -> int:
        return clamp(level, 0, 100) if self.segmented else round(clamp(level, 0, 255) * 100 / 255)

    def brightness_payloads(self, value_percent: int) -> list[bytes]:
        return [_frame(0x04, self._level(value_percent))]

    def color_payloads(self, red: int, green: int, blue: int) -> list[bytes]:
        rgb = tuple(clamp(channel, 0, 255) for channel in (red, green, blue))
        if self.segmented:
            return [_frame(0x05, 0x15, 0x01, *rgb, 0, 0, 0, 0, 0, *_ALL_SEGMENTS)]
        return [_frame(0x05, 0x02, *rgb)]

    # Reading back power and brightness, asked the way the H617A is.
    def state_query_payloads(self) -> list[bytes]:
        return [_POWER_QUERY, _BRIGHTNESS_QUERY]

    def read_state(self, frame: bytes, state: DeviceState) -> DeviceState | None:
        frame = bytes(frame)
        if len(frame) != 20 or frame[0] != 0xAA or reduce(xor, frame[:19]) != frame[19]:
            return None
        if frame[1] == 0x01:
            return replace(state, power=bool(frame[2]))
        if frame[1] == 0x04:
            return replace(state, brightness=self._percent(frame[2]))
        return None

    def state_complete(self, state: DeviceState) -> bool:
        return state.power is not None and state.brightness is not None
