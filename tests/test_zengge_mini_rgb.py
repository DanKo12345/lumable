from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.ble as ble_module
from app.ble import BleController, ProtocolCompatibilityError
from app.ble_drivers import detect_connected_driver, detect_scan_driver
from app.ble_drivers.zengge_mini_rgb import SERVICE_UUID, WRITE_UUID, ZenggeMiniRGBDriver
from app.scan_observations import ScanObservations
from app.scan_snapshot import AdvertisementRecord


def _identity(product: int = 0x33, version: int = 6) -> bytes:
    data = bytearray(27)
    data[1] = version
    data[8:10] = product.to_bytes(2, "big")
    data[14] = 0x23
    return bytes(data)


def _gatt(*, size: int = 182, service: str = SERVICE_UUID):
    return [SimpleNamespace(uuid=service, characteristics=[SimpleNamespace(
        uuid=WRITE_UUID, properties=["write-without-response"], max_write_without_response_size=size,
    )])]


def test_only_the_documented_legacy_identity_qualifies():
    record = AdvertisementRecord(name="LEDnetWF-demo", manufacturer_data={0x5A00: _identity().hex()})
    assert ZenggeMiniRGBDriver.matches_advertisement(record)
    for data in (_identity(0x35), _identity(version=7), _identity()[:-1]):
        assert not ZenggeMiniRGBDriver.matches_advertisement(replace(record, manufacturer_data={0x5A00: data.hex()}))
    assert not ZenggeMiniRGBDriver.matches_advertisement(replace(record, service_data={"5a00": "01"}))
    assert detect_scan_driver(record.name, [SERVICE_UUID]) is None
    assert detect_connected_driver(record.name, _gatt(), preferred_id=ZenggeMiniRGBDriver.id) is None
    assert detect_connected_driver("", _gatt(), preferred_id=ZenggeMiniRGBDriver.id) is None


def test_zengge_commands_match_documented_frames_and_scale_rgb():
    driver = ZenggeMiniRGBDriver()
    assert driver.power_payloads(True) == [bytes.fromhex("00 00 80 00 00 0d 0e 0b 3b 23 00 00 00 00 00 00 00 00 00 00 5e")]
    assert driver.power_payloads(False)[0][8:10] == bytes((0x3B, 0x24))
    assert driver.supports_brightness() and driver.brightness_payloads(50) == []
    assert driver.color_payloads(255, 64, 0) == [bytes.fromhex("00 02 80 00 00 09 0a 0b 31 80 20 00 00 00 f0 0f d0")]
    assert driver.pick_write_characteristic(_gatt(size=20)) is None
    assert driver.pick_write_characteristic(_gatt(service="ffe0")) is None


def test_scan_and_connection_require_both_evidence_sources(monkeypatch):
    async def scenario():
        controller = BleController()
        try:
            device = SimpleNamespace(address="02:00:00:00:00:33", name="LEDnetWF-demo")
            seen = ScanObservations()
            seen.observe(device, SimpleNamespace(manufacturer_data={0x5A00: _identity()}))
            monkeypatch.setattr(controller, "_listen_for_advertisements", AsyncMock(return_value=seen))
            await controller._scan()
            row, = controller._last_scan_results
            assert row["experimental"] and row["supported"] and row["driver_id"] == ZenggeMiniRGBDriver.id
            client = SimpleNamespace(services=_gatt(), connect=AsyncMock(), disconnect=AsyncMock())
            monkeypatch.setattr(ble_module, "BleakClient", lambda *args, **kwargs: client)
            monkeypatch.setattr(ble_module.BleakScanner, "find_device_by_address", AsyncMock(return_value=device))
            link = await controller._establish_connection(device.address, ZenggeMiniRGBDriver.id)
            assert isinstance(link.driver, ZenggeMiniRGBDriver)
            assert [item.uuid for item in link.write_characteristics] == [WRITE_UUID]
            client.services = _gatt(size=20)
            with pytest.raises(ProtocolCompatibilityError):
                await controller._establish_connection(device.address, ZenggeMiniRGBDriver.id, force_driver_id="bledom")
            client.disconnect.assert_awaited_once()
        finally:
            controller.shutdown()

    asyncio.run(scenario())
