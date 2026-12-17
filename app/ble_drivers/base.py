from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from bleak.backends.characteristic import BleakGATTCharacteristic


def normalize_uuid(value: Any) -> str:
    return str(value).lower()


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def packet(*values: int) -> bytes:
    return bytes(values)


def scale_percent_to_byte(value: int) -> int:
    value = clamp(value, 0, 100)
    return round((value / 100) * 255)


@dataclass(slots=True, frozen=True)
class EffectPreset:
    key: str
    code: int


@dataclass(slots=True, frozen=True)
class EffectSequence:
    frames: tuple[bytes, ...]
    interval_seconds: float


@dataclass(slots=True, frozen=True)
class EffectAnimation:
    """An effect the controller cannot run itself, so the app plays it: the
    colour of the whole strip ``seconds`` after the start, sent every
    ``interval_seconds`` for as long as the effect is selected."""

    color_at: Callable[[float], tuple[int, int, int]]
    interval_seconds: float


RGB = tuple[int, int, int]


@dataclass(slots=True, frozen=True)
class DeviceState:
    """What a controller says it is showing, as read back from it.

    ``None`` means the controller has not said (yet). ``effect_code`` is the
    driver's own effect code, 0 for a plain colour; it stays ``None`` when the
    strip runs something LumaBLE has no name for. ``rgb`` is set only when the
    whole strip shows one colour; ``segment_colors`` keeps the parts otherwise.
    """

    power: bool | None = None
    brightness: int | None = None
    rgb: RGB | None = None
    effect_code: int | None = None
    white: int | None = None
    segment_colors: tuple[RGB | None, ...] = ()
    segment_brightness: tuple[int | None, ...] = ()


class LedBleDriver:
    id = "generic"
    display_name = "Generic BLE LED"
    transport = "BLE"
    protocol_notes = ""
    allow_protocol_guess = True
    minimum_brightness_percent = 0
    brightness_via_rgb = False
    name_tokens: tuple[str, ...] = ()
    scan_service_uuids: frozenset[str] = frozenset()
    known_write_uuids: frozenset[str] = frozenset()
    interesting_service_uuids: frozenset[str] = frozenset()
    effects: tuple[EffectPreset, ...] = ()
    # Some controllers close a link that has carried nothing for a while. Those
    # drivers name a harmless packet and how often an idle link has to carry it.
    keepalive_interval_seconds: float | None = None

    def keepalive_payload(self) -> bytes | None:
        return None

    # A driver written from published protocol notes, never run on the
    # controller by LumaBLE. The app says so, and asks to hear how it went.
    experimental = False

    def experimental_for_scan(self, name: str) -> bool:
        return self.experimental

    def fresh(self) -> LedBleDriver:
        """A new driver of the same kind for one connection. Drivers remember
        things about the controller they drive (its brightness, which command
        variant it took, which model it is), so two strips must never share one."""
        return type(self)()

    def greeting(self) -> EffectSequence | None:
        """What some controllers need to hear right after connecting before
        they take commands, or None."""
        return None

    # Whether the greeting leaves the strip switched off (true of MELK's).
    greeting_switches_off = False

    def effect_animation(self, code: int) -> EffectAnimation | None:
        """The animation the app plays for effect ``code``, if it is one."""
        return None

    # Reading the state back. A driver that can names the characteristics its
    # controller answers on, the questions to ask, and how to read an answer.
    # The default reads nothing, and the app keeps showing what it last sent.
    state_notify_uuids: tuple[str, ...] = ()

    def state_query_payloads(self) -> list[bytes]:
        return []

    def is_state_query(self, payload: bytes) -> bool:
        """Whether ``payload`` only asks: writing it changes nothing on the strip."""
        return payload in self.state_query_payloads() or payload == self.keepalive_payload()

    def read_state(self, frame: bytes, state: DeviceState) -> DeviceState | None:
        """``state`` with what ``frame`` says added, or None if it says nothing."""
        return None

    def state_complete(self, state: DeviceState) -> bool:
        """Whether every answer to ``state_query_payloads`` has arrived."""
        return state.power is not None

    # A white LED of its own. Known only once the controller has said so (see
    # read_state); until then the app's colour temperature mixes white from RGB.
    def has_white_channel(self) -> bool:
        return False

    def white_mixes_with_color(self) -> bool:
        """True: the white LED adds to the colour. False: the strip shows either
        its colour or its white, and picking one turns the other off."""
        return False

    def white_payloads(self, level_percent: int) -> list[bytes]:
        return []

    def shown_color(self, rgb: RGB) -> RGB:
        """The colour the strip reports after being sent ``rgb``. Drivers that
        dim by scaling the colour itself get it back scaled."""
        return rgb

    def reset_runtime_state(self) -> None:
        return None

    def remember_brightness(self, value_percent: int) -> None:
        return None

    def matches_scan(self, name: str, service_uuids: Iterable[str]) -> bool:
        lowered_name = (name or "").lower()
        normalized_service_uuids = {normalize_uuid(uuid) for uuid in service_uuids}
        return bool(
            any(token in lowered_name for token in self.name_tokens)
            or normalized_service_uuids & (self.scan_service_uuids | self.interesting_service_uuids)
        )

    def matches_services(self, name: str, services: Iterable[Any]) -> bool:
        lowered_name = (name or "").lower()
        service_uuid_set: set[str] = set()
        characteristic_uuid_set: set[str] = set()

        for service in services:
            service_uuid = normalize_uuid(service.uuid)
            service_uuid_set.add(service_uuid)
            for characteristic in service.characteristics:
                characteristic_uuid_set.add(normalize_uuid(characteristic.uuid))

        if any(token in lowered_name for token in self.name_tokens):
            return True
        known = self.scan_service_uuids | self.interesting_service_uuids | self.known_write_uuids
        return bool(service_uuid_set & known or characteristic_uuid_set & known)

    def pick_write_characteristic(self, services: Iterable[Any]) -> BleakGATTCharacteristic | None:
        exact_match = None
        service_match = None
        generic_write = None
        known_uuid_match = None

        for service in services:
            service_uuid = normalize_uuid(service.uuid)
            for characteristic in service.characteristics:
                properties = {prop.lower() for prop in characteristic.properties}
                char_uuid = normalize_uuid(characteristic.uuid)
                looks_writable = bool({"write", "write-without-response"} & properties)

                if looks_writable and char_uuid in self.known_write_uuids and known_uuid_match is None:
                    known_uuid_match = characteristic

                if not looks_writable:
                    continue

                if char_uuid in self.known_write_uuids:
                    exact_match = characteristic
                elif service_uuid in self.interesting_service_uuids and service_match is None:
                    service_match = characteristic
                elif generic_write is None:
                    generic_write = characteristic

        return exact_match or known_uuid_match or service_match or generic_write

    def collect_write_characteristics(self, services: Iterable[Any]) -> list[BleakGATTCharacteristic]:
        candidates: list[BleakGATTCharacteristic] = []
        seen: set[str] = set()

        for service in services:
            for characteristic in service.characteristics:
                char_uuid = normalize_uuid(characteristic.uuid)
                properties = {prop.lower() for prop in characteristic.properties}
                looks_writable = bool({"write", "write-without-response"} & properties)
                if not looks_writable:
                    continue
                if char_uuid in seen:
                    continue
                candidates.append(characteristic)
                seen.add(char_uuid)

        return candidates

    def power_payloads(self, enabled: bool) -> list[bytes]:
        raise NotImplementedError

    def color_payloads(self, red: int, green: int, blue: int) -> list[bytes]:
        raise NotImplementedError

    def brightness_payloads(self, value_percent: int) -> list[bytes]:
        raise NotImplementedError

    def supports_brightness(self) -> bool:
        """Whether this driver has a brightness command, asked without using it.

        Answering by calling ``brightness_payloads`` would be a side effect:
        several drivers remember the value they were handed and use it for the
        next colour write. Drawing the device card must not decide how bright
        the next command turns out.
        """
        return type(self).brightness_payloads is not LedBleDriver.brightness_payloads

    def effect_payload(self, code: int) -> bytes | None:
        return None

    def effect_sequence(self, code: int) -> EffectSequence | None:
        return None

    def effect_payload_with_speed(self, code: int, value_percent: int) -> bytes | None:
        return self.effect_payload(code)

    def speed_payload(self, value_percent: int) -> bytes | None:
        return None

    def supports_effect_speed(self) -> bool:
        return self.speed_payload(50) is not None
