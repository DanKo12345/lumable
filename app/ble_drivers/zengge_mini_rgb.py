"""LEDnetWF Mini RGB product 0x33, based on the documented legacy profile."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from bleak.backends.characteristic import BleakGATTCharacteristic

from app.ble_drivers.base import LedBleDriver, clamp, normalize_uuid
from app.scan_snapshot import AdvertisementRecord

SERVICE_UUID = "0000ffff-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"


class ZenggeMiniRGBDriver(LedBleDriver):
    id = "zengge_mini_rgb"
    brightness_via_rgb = True
    display_name = "Zengge LEDnetWF Mini RGB (0x33)"
    protocol_notes = "Legacy LEDnetWF Mini RGB (0x33); experimental power and brightness-scaled whole-strip RGB."
    experimental = True
    allow_protocol_guess = False

    def __init__(self) -> None:
        self._sequence = 0
        self._brightness = 100

    @staticmethod
    def matches_advertisement(record: AdvertisementRecord) -> bool:
        if not record.name.strip().lower().startswith("lednetwf") or record.service_data:
            return False
        payloads = [payload for company, payload in record.manufacturer_data.items() if 0x5A00 <= company <= 0x5AFF]
        if len(payloads) != 1:
            return False
        try:
            identity = bytes.fromhex(payloads[0])
        except ValueError:
            return False
        return (
            len(identity) == 27 and identity[1] in (5, 6)
            and identity[8:10] == b"\x00\x33" and identity[14] in (0x23, 0x24)
        )

    def matches_scan(self, name: str, service_uuids: Iterable[str]) -> bool:
        return False  # a name or shared service alone is not enough

    def matches_services(self, name: str, services: Iterable[Any]) -> bool:
        return False  # the transport calls pick_write_characteristic only after advert validation

    def pick_write_characteristic(self, services: Iterable[Any]) -> BleakGATTCharacteristic | None:
        for service in services:
            if normalize_uuid(service.uuid) != SERVICE_UUID:
                continue
            for characteristic in service.characteristics:
                if normalize_uuid(characteristic.uuid) == WRITE_UUID and any(
                    prop.lower() == "write-without-response" for prop in characteristic.properties
                ):
                    if getattr(characteristic, "max_write_without_response_size", 0) >= 21:
                        return characteristic
        return None

    def collect_write_characteristics(self, services: Iterable[Any]) -> list[BleakGATTCharacteristic]:
        target = self.pick_write_characteristic(services)
        return [target] if target is not None else []

    def _frame(self, body: bytes) -> bytes:
        payload = body + bytes((sum(body) & 0xFF,))
        length = len(payload)
        header = bytes((0, self._sequence, 0x80, 0, 0, length, length + 1, 0x0B))
        self._sequence = (self._sequence + 1) & 0xFF
        return header + payload

    def power_payloads(self, enabled: bool) -> list[bytes]:
        return [self._frame(bytes((0x3B, 0x23 if enabled else 0x24, *([0] * 10))))]

    def remember_brightness(self, value_percent: int) -> None:
        self._brightness = clamp(value_percent, 0, 100)

    def brightness_payloads(self, value_percent: int) -> list[bytes]:
        self.remember_brightness(value_percent)
        return []  # the caller reapplies RGB at the new brightness

    def color_payloads(self, red: int, green: int, blue: int) -> list[bytes]:
        colours = (round(clamp(value, 0, 255) * self._brightness / 100) for value in (red, green, blue))
        return [self._frame(bytes((0x31, *colours, 0, 0, 0xF0, 0x0F)))]
