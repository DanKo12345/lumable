from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.ble_drivers.base import (
    EffectPreset,
    EffectSequence,
    LedBleDriver,
    clamp,
    normalize_uuid,
    packet,
    scale_percent_to_byte,
)

TARGET_SERVICE_UUID = "92053be9-a2b2-d3c5-eab1-15e3cea66b2c"


def build_power_command(enabled: bool) -> bytes:
    if enabled:
        return packet(0x7E, 0x00, 0x04, 0xF0, 0x00, 0x01, 0xFF, 0x00, 0xEF)
    return packet(0x7E, 0x00, 0x04, 0x00, 0x00, 0x00, 0xFF, 0x00, 0xEF)


def build_alt_power_command(enabled: bool) -> bytes:
    return packet(0xCC, 0x23 if enabled else 0x24, 0x33)


def build_color_command(red: int, green: int, blue: int) -> bytes:
    return packet(0x7E, 0x00, 0x05, 0x03, clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255), 0x00, 0xEF)


def build_alt_color_command(red: int, green: int, blue: int) -> bytes:
    return packet(0x56, clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255), 0x00, 0xF0, 0xAA)


def build_brightness_command(value: int) -> bytes:
    return packet(0x7E, 0x00, 0x01, clamp(value, 0, 100), 0x00, 0x00, 0x00, 0x00, 0xEF)


def build_alt_brightness_command(value: int) -> bytes:
    return packet(0x56, 0x00, 0x00, 0x00, clamp(value, 0, 255), 0x0F, 0xAA)


def build_speed_command(value: int) -> bytes:
    return packet(0x7E, 0x00, 0x02, clamp(value, 0, 100), 0x00, 0x00, 0x00, 0x00, 0xEF)


BLEDOM_EFFECTS: tuple[EffectPreset, ...] = (
    EffectPreset("static_color", 0),
    EffectPreset("jump_rgb", 0x87),
    EffectPreset("jump_rgb_cmyw", 0x88),
    EffectPreset("fade_spectrum", 0x89),
    EffectPreset("smooth_rainbow", 0x8A),
    EffectPreset("fade_red", 0x8B),
    EffectPreset("fade_green", 0x8C),
    EffectPreset("fade_blue", 0x8D),
    EffectPreset("fade_yellow", 0x8E),
    EffectPreset("fade_cyan", 0x8F),
    EffectPreset("fade_magenta", 0x90),
    EffectPreset("fade_white", 0x91),
    EffectPreset("fade_red_green", 0x92),
    EffectPreset("fade_red_blue", 0x93),
    EffectPreset("fade_green_blue", 0x94),
    EffectPreset("flash_spectrum", 0x95),
    EffectPreset("flash_red", 0x96),
    EffectPreset("flash_green", 0x97),
    EffectPreset("flash_blue", 0x98),
    EffectPreset("flash_yellow", 0x99),
    EffectPreset("flash_cyan", 0x9A),
    EffectPreset("flash_magenta", 0x9B),
    EffectPreset("flash_white", 0x9C),
)

BLEDOM_EFFECT_CODES = frozenset(effect.code for effect in BLEDOM_EFFECTS if effect.code != 0)


def build_effect_command(code: int) -> bytes:
    return packet(0x7E, 0x00, 0x03, int(code), 0x03, 0x00, 0x00, 0x00, 0xEF)

# -- Models that take other bytes ------------------------------------------
#
# ELK-BLEDOM is a family of clones, and several of them want the same commands
# with other bytes in them. These are the models whose bytes are known to differ,
# from the elkbledom Home Assistant integration (MIT; see THIRD_PARTY_NOTICES).
# None of them has been run by LumaBLE: a strip that matches one is marked
# experimental. Every other name, ELK-BLEDOM itself included, keeps the bytes
# below that have always worked, with the variant learnt per strip.
#
# A template holds bytes and the letters r, g, b (colour), i (brightness, 0-100)
# and v (effect code or speed, 0-100).
_FFE1_WRITE_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
# Triones controllers advertise this name too. In a scan it stays theirs; on
# connecting, an FFE1 characteristic says it is one of these instead.
_SHARED_WITH_TRIONES = "ledble"
_HEADER_7 = "7e 07 04 ff 00 01 02 01 ef", "7e 07 04 00 00 00 02 01 ef"
_HEADER_4 = "7e 04 04 f0 00 01 ff 00 ef", "7e 04 04 00 00 00 ff 00 ef"
_PLAIN_ON = "7e 00 04 01 00 00 00 00 ef", "7e 00 04 00 00 00 ff 00 ef"
_COLOUR = "7e 00 05 03 r g b 00 ef"
_MELK_EFFECT, _MELK_SPEED = "7e 05 03 v 06 ff ff 00 ef", "7e 04 02 v ff ff ff 00 ef"
# MELK will not take commands until it has heard this, and the last frame of it
# switches the strip off.
_MELK_GREETING = EffectSequence((packet(0x7E, 0x07, 0x83), packet(0x7E, 0x04, 0x04)), 1.0)
# MELK effects have codes of their own; only those LumaBLE already has a name for.
_MELK_O_EFFECTS = (
    EffectPreset("static_color", 0),
    EffectPreset("smooth_rainbow", 0x10),
    EffectPreset("jump_rgb", 0x80),
    EffectPreset("fade_spectrum", 0x90),
)
_MELK_EFFECTS = (EffectPreset("static_color", 0), EffectPreset("fade_spectrum", 0x05))


@dataclass(frozen=True, slots=True)
class ElkModel:
    prefix: str  # what the advertised name starts with, lower case
    power: tuple[str, str]  # on, off
    colour: str = _COLOUR
    brightness: str = "7e 00 01 i 00 00 00 00 ef"
    effect: str = "7e 00 03 v 03 00 00 00 ef"
    speed: str = "7e 00 02 v 00 00 00 00 ef"
    effects: tuple[EffectPreset, ...] | None = None  # None: the usual 23
    greeting: EffectSequence | None = None
    writes_ffe1: bool = False  # found only by name and an FFE1 characteristic


# Longest prefix first, so ELK-BLEDOM0E is not taken for something shorter.
ELK_MODELS: tuple[ElkModel, ...] = (
    ElkModel(
        "elk-bledom0e", _HEADER_7, colour="7e 07 05 03 r g b 0a ef", brightness="7e 04 01 i 01 ff 02 01 ef",
        effect="7e 07 03 v 03 ff ff 00 ef", speed="7e 07 02 v 00 00 00 00 ef",
    ),
    ElkModel(
        "elk-bledob", _HEADER_7, colour="7e 07 05 03 r g b 0a ef", brightness="7e 04 01 i 01 ff 02 01 ef",
        effect="7e 07 03 v 03 ff ff 00 ef", speed="7e 07 02 v 00 00 00 00 ef",
    ),
    ElkModel("elk-bleddm", _HEADER_4, brightness="7e 04 01 i ff 00 ff 00 ef"),
    ElkModel("elk-lampl", _PLAIN_ON, brightness="7e 04 01 i ff 00 ff 00 ef"),
    ElkModel("elk-bulb2", ("7e 00 04 f0 00 01 ff 00 ef", "7e 00 04 00 00 00 ff 00 ef"),
             brightness="7e 04 01 i ff 00 ff 00 ef"),
    ElkModel("elk-bulb", _PLAIN_ON, brightness="7e 04 01 i ff 00 ff 00 ef"),
    ElkModel(
        "melk-og10", ("7e 07 04 ff 00 01 02 01 ef", "7e 07 04 00 00 00 02 00 ef"),
        brightness="7e 04 01 i ff 00 ff 00 ef", effect=_MELK_EFFECT, speed=_MELK_SPEED,
        effects=_MELK_O_EFFECTS, greeting=_MELK_GREETING,
    ),
    ElkModel(
        "melk-oa21", _HEADER_4, brightness="7e 04 01 i 01 ff ff 00 ef", effect=_MELK_EFFECT, speed=_MELK_SPEED,
        effects=(EffectPreset("static_color", 0),), greeting=_MELK_GREETING,
    ),
    ElkModel(
        "melk-o", _HEADER_4, brightness="7e 04 01 i 01 ff ff 00 ef", effect=_MELK_EFFECT, speed=_MELK_SPEED,
        effects=_MELK_O_EFFECTS, greeting=_MELK_GREETING,
    ),
    ElkModel(
        "melk", _PLAIN_ON, brightness="7e 04 01 i ff 00 ff 00 ef", effect=_MELK_EFFECT, speed=_MELK_SPEED,
        effects=_MELK_EFFECTS, greeting=_MELK_GREETING,
    ),
    ElkModel(
        "jackyled", ("7e 04 04 01 ff ff ff 00 ef", "7e 04 04 00 00 00 00 00 ef"),
        colour="7e 07 05 03 r b g 00 ef",  # this one takes red, blue, green
        brightness="7e 04 01 i ff ff ff 00 ef", effect="7e 05 03 v 03 ff ff 00 ef", writes_ffe1=True,
    ),
    ElkModel(
        "xrocker", ("7b ff 04 01 ff ff ff ff bf", "7b ff 04 00 ff ff ff ff bf"),
        colour="7b ff 05 03 r g b ff bf", brightness="7b 04 01 i ff ff ff ff bf",
        effect="7b ff 03 v 03 ff ff ff bf", speed="7b ff 02 v ff ff ff ff bf", writes_ffe1=True,
    ),
    ElkModel("ledble", _PLAIN_ON, writes_ffe1=True),
)


def elk_model_for(name: str | None) -> ElkModel | None:
    lowered = (name or "").strip().lower()
    for model in ELK_MODELS:
        if lowered.startswith(model.prefix):
            return model
    return None


def _fill(template: str, **values: int) -> bytes:
    out = []
    for token in template.split():
        if token in values:
            out.append(clamp(values[token], 0, 255))
        else:
            out.append(int(token, 16))
    return bytes(out)


BLEDOM_DETECTION_SERVICE_UUIDS = frozenset(
    {
        TARGET_SERVICE_UUID,
        "0000fff0-0000-1000-8000-00805f9b34fb",
    }
)

BLEDOM_DETECTION_CHARACTERISTIC_UUIDS = frozenset(
    {
        "0000fff3-0000-1000-8000-00805f9b34fb",
        "0000fff4-0000-1000-8000-00805f9b34fb",
        TARGET_SERVICE_UUID,
    }
)


class BledomDriver(LedBleDriver):
    id = "bledom"
    display_name = "BLEDOM"
    name_tokens = ("bledom", "elk-bledom")
    protocol_notes = "ELK-BLEDOM and its clones; other ELK, MELK, JACKYLED and XROCKER models are experimental."
    scan_service_uuids = frozenset({TARGET_SERVICE_UUID})
    known_write_uuids = frozenset(
        {
            "0000fff3-0000-1000-8000-00805f9b34fb",
            "0000fff4-0000-1000-8000-00805f9b34fb",
            "0000ffd9-0000-1000-8000-00805f9b34fb",
            "0000fff0-0000-1000-8000-00805f9b34fb",
            "0000ffe1-0000-1000-8000-00805f9b34fb",
            "0000ffe2-0000-1000-8000-00805f9b34fb",
            "0000ffe9-0000-1000-8000-00805f9b34fb",
            TARGET_SERVICE_UUID,
        }
    )
    interesting_service_uuids = frozenset(
        {
            TARGET_SERVICE_UUID,
            "0000fff0-0000-1000-8000-00805f9b34fb",
            "0000ffe0-0000-1000-8000-00805f9b34fb",
        }
    )
    def __init__(self) -> None:
        self._working_variants: dict[str, str] = {}
        self._model: ElkModel | None = None

    def reset_runtime_state(self) -> None:
        self._working_variants = {}

    def configure_for_device(self, name: str | None) -> None:
        """Pick the bytes for this strip by the name it advertises."""
        self._model = elk_model_for(name)

    @property
    def experimental(self) -> bool:  # type: ignore[override]
        return self._model is not None

    def experimental_for_scan(self, name: str) -> bool:
        return elk_model_for(name) is not None

    @property
    def effects(self) -> tuple[EffectPreset, ...]:  # type: ignore[override]
        if self._model is not None and self._model.effects is not None:
            return self._model.effects
        return BLEDOM_EFFECTS

    def greeting(self) -> EffectSequence | None:
        return self._model.greeting if self._model is not None else None

    @property
    def greeting_switches_off(self) -> bool:  # type: ignore[override]
        return self.greeting() is not None

    def remember_working_payload(self, payload: bytes) -> None:
        if not payload:
            return
        kind = self._payload_kind(payload)
        if kind is None:
            return
        if payload[0] == 0x7E:
            self._working_variants[kind] = "primary"
        elif payload[0] in {0xCC, 0x56}:
            self._working_variants[kind] = "alt"

    def _variant_payloads(self, kind: str, primary: bytes, alternate: bytes, *, prefer_alt_first: bool = False) -> list[bytes]:
        variant = self._working_variants.get(kind)
        if variant == "primary":
            return [primary]
        if variant == "alt":
            return [alternate]
        if prefer_alt_first:
            return [alternate, primary]
        return [primary, alternate]

    @staticmethod
    def _payload_kind(payload: bytes) -> str | None:
        if len(payload) >= 9 and payload[0] == 0x7E:
            command = payload[2]
            if command == 0x04:
                return "power"
            if command == 0x05:
                return "color"
            if command == 0x01:
                return "brightness"
        if len(payload) == 3 and payload[0] == 0xCC:
            return "power"
        if len(payload) == 7 and payload[0] == 0x56:
            if payload[1:4] == b"\x00\x00\x00" and payload[5:] == b"\x0f\xaa":
                return "brightness"
            return "color"
        return None

    def matches_scan(self, name: str, service_uuids: Iterable[str]) -> bool:
        lowered_name = (name or "").lower()
        normalized_service_uuids = {normalize_uuid(uuid) for uuid in service_uuids}
        if any(token in lowered_name for token in self.name_tokens):
            return True
        model = elk_model_for(name)
        if model is not None and model.prefix != _SHARED_WITH_TRIONES:
            return True
        return bool(normalized_service_uuids & BLEDOM_DETECTION_SERVICE_UUIDS)

    def matches_services(self, name: str, services: Iterable[Any]) -> bool:
        lowered_name = (name or "").lower()
        if any(token in lowered_name for token in self.name_tokens):
            return True

        service_uuid_set: set[str] = set()
        characteristic_uuid_set: set[str] = set()
        for service in services:
            service_uuid_set.add(normalize_uuid(service.uuid))
            for characteristic in service.characteristics:
                characteristic_uuid_set.add(normalize_uuid(characteristic.uuid))

        model = elk_model_for(name)
        if model is not None:
            # LEDBLE is also a Triones name: only the FFE1 kind is this family.
            return not model.writes_ffe1 or _FFE1_WRITE_UUID in characteristic_uuid_set
        return bool(
            service_uuid_set & BLEDOM_DETECTION_SERVICE_UUIDS
            or characteristic_uuid_set & BLEDOM_DETECTION_CHARACTERISTIC_UUIDS
        )

    def power_payloads(self, enabled: bool) -> list[bytes]:
        if self._model is not None:
            return [_fill(self._model.power[0 if enabled else 1])]
        return self._variant_payloads("power", build_power_command(enabled), build_alt_power_command(enabled))

    def color_payloads(self, red: int, green: int, blue: int) -> list[bytes]:
        if self._model is not None:
            return [_fill(self._model.colour, r=red, g=green, b=blue)]
        return self._variant_payloads("color", build_color_command(red, green, blue), build_alt_color_command(red, green, blue))

    def brightness_payloads(self, value_percent: int) -> list[bytes]:
        if self._model is not None:
            return [_fill(self._model.brightness, i=clamp(value_percent, 0, 100))]
        return self._variant_payloads(
            "brightness",
            build_brightness_command(value_percent),
            build_alt_brightness_command(scale_percent_to_byte(value_percent)),
        )

    def effect_payload(self, code: int) -> bytes | None:
        if self._model is not None:
            if int(code) == 0 or int(code) not in {effect.code for effect in self.effects}:
                return None
            return _fill(self._model.effect, v=int(code))
        if int(code) not in BLEDOM_EFFECT_CODES:
            return None
        return build_effect_command(code)

    def speed_payload(self, value_percent: int) -> bytes | None:
        if self._model is not None:
            return _fill(self._model.speed, v=clamp(value_percent, 0, 100))
        return build_speed_command(value_percent)
