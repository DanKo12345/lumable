from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import app.ble as ble_module
from app.ble import NO_TARGET, BleController, BleOperationResult, ProtocolCompatibilityError
from app.ble_drivers.banlanx import BANLANX_SERVICE_UUID
from app.ble_drivers.base import DeviceState
from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.ble_drivers.zengge_mini_rgb import ZenggeMiniRGBDriver
from app.scan_observations import ScanObservations
from app.scan_snapshot import AdvertisementRecord, GattInspection, GattService, ScanSnapshot
from app.strip_check_report import build_strip_check_report

TARGET = "02:AA:BB:CC:DD:EE"
OTHER = "02:AB:BC:CD:DE:EF"


def test_sp630e_signature_beats_a_shared_service_and_blocks_writes(monkeypatch):
    async def scenario():
        controller = BleController()
        try:
            seen = ScanObservations()
            seen.observe(
                SimpleNamespace(address=TARGET, name=None),
                SimpleNamespace(service_uuids=[BANLANX_SERVICE_UUID], manufacturer_data={0x5053: b"\x1f\x10"}),
            )
            monkeypatch.setattr(controller, "_listen_for_advertisements", AsyncMock(return_value=seen))
            await controller._scan()
            entry, = controller._last_scan_results
            assert entry["known_id"] == "banlanx_sp630e"
            assert entry["supported"] is False
            assert TARGET not in controller._scan_driver_hints
            find = AsyncMock()
            monkeypatch.setattr(ble_module.BleakScanner, "find_device_by_address", find)
            with pytest.raises(ProtocolCompatibilityError):
                await controller._establish_connection(TARGET.lower(), "banlanx", force_driver_id="banlanx")
            find.assert_not_awaited()
        finally:
            controller.shutdown()

    asyncio.run(scenario())


def test_report_is_selected_and_has_no_raw_identifiers():
    advert = AdvertisementRecord(
        name="private name", address=TARGET,
        manufacturer_data={0x5053: "1f1002aabbccddee"},
        service_data={"fff0": "private-data"}, service_uuids=(BANLANX_SERVICE_UUID,),
    )
    other = AdvertisementRecord(name="neighbour", address=OTHER, service_uuids=("ffff",), manufacturer_data={22: "ab"})
    snapshot = ScanSnapshot(
        records=(advert, other), inspections=(
            GattInspection(TARGET, advert.name, (GattService("ffe0"), GattService("00000000-0000-0000-0000-02aabbccddee"))),
            GattInspection(OTHER, other.name, error="error with address"),
        ),
    )
    data = build_strip_check_report(
        snapshot, TARGET.lower(), connected={"device": {"address": OTHER}, "driver": {"id": "govee_h617a"}},
        outcome="no_change",
    )
    assert data is not None
    assert data["model"] == "banlanx_sp630e"
    assert data["manufacturer_ids"] == [0x5053]
    assert data["services"] == [{"uuid": "ffe0", "characteristics": []}]
    assert data["advertised_services"] == [BANLANX_SERVICE_UUID]
    assert data["driver"] == ""
    assert data["colour"] == "no_change"
    serial = json.dumps(data).lower()
    for private in (TARGET, OTHER, "02aabbccddee", "private", "neighbour", "ffff"):
        assert private.lower() not in serial
    assert build_strip_check_report(snapshot, "unrelated", connected={}) is None


def test_colour_test_checks_dimmed_state_before_colour_and_restores_in_order(monkeypatch):
    monkeypatch.setattr(ble_module.asyncio, "sleep", AsyncMock())
    driver = GoveeH617ADriver()
    state = DeviceState(power=True, effect_code=0, brightness=65, rgb=(140, 50, 20))
    send = AsyncMock(return_value=True)
    state_reader = AsyncMock(return_value=DeviceState(power=True, effect_code=0, brightness=5, rgb=state.rgb))
    assert asyncio.run(BleController._show_check_colour(send, state_reader, driver, state))
    assert [call.args[0] for call in send.await_args_list] == [
        driver.brightness_payloads(5), driver.color_payloads(32, 96, 255),
        driver.color_payloads(*state.rgb), driver.brightness_payloads(65),
    ]
    assert all(packet[1] != 1 for call in send.await_args_list for packet in call.args[0])


def test_colour_test_never_turns_on_or_changes_colour_if_dimming_was_not_confirmed():
    driver = GoveeH617ADriver()
    send = AsyncMock(return_value=True)
    read = AsyncMock(return_value=None)
    off = DeviceState(power=False, brightness=75, rgb=(1, 2, 3), effect_code=0)
    assert not asyncio.run(BleController._show_check_colour(send, read, driver, off))
    send.assert_not_awaited()
    lit = DeviceState(power=True, brightness=3, rgb=(1, 2, 3), effect_code=0)
    assert not asyncio.run(BleController._show_check_colour(send, read, driver, lit))
    assert [call.args[0] for call in send.await_args_list] == [driver.brightness_payloads(3)] * 2


def test_colour_test_does_not_raise_brightness_if_restore_failed(monkeypatch):
    monkeypatch.setattr(ble_module.asyncio, "sleep", AsyncMock())
    driver = GoveeH617ADriver()
    state = DeviceState(power=True, effect_code=0, brightness=65, rgb=(140, 50, 20))
    send = AsyncMock(side_effect=(True, True, False))
    read = AsyncMock(return_value=DeviceState(power=True, effect_code=0, brightness=5, rgb=state.rgb))
    assert not asyncio.run(BleController._show_check_colour(send, read, driver, state))
    assert [call.args[0] for call in send.await_args_list] == [
        driver.brightness_payloads(5), driver.color_payloads(32, 96, 255), driver.color_payloads(*state.rgb),
    ]


def test_colour_check_never_reads_or_writes_a_different_primary():
    async def scenario():
        controller = BleController()
        try:
            controller._device = SimpleNamespace(address=OTHER, name="Govee_H617A")
            controller._driver = GoveeH617ADriver()
            controller._client = SimpleNamespace(is_connected=True, disconnect=AsyncMock())
            controller._write_characteristic = SimpleNamespace(uuid="control")
            controller._query_device_state = AsyncMock()
            assert await controller._check_primary_colour(TARGET) is NO_TARGET
            controller._query_device_state.assert_not_awaited()
        finally:
            controller.shutdown()

    asyncio.run(scenario())


def test_window_checks_selected_device_and_asks_after_a_colour_check(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        inspect = Mock()
        monkeypatch.setattr(window._ble, "inspect_device", inspect)
        window._ble_events.populate_devices([
            {"address": TARGET, "name": "Govee_H617A_1234"},
            {"address": OTHER, "name": "Another strip"},
        ])
        window.device_combo.setCurrentIndex(window._ble_events._index_of_address(TARGET))
        window.strip_check_button.click()
        token = window._inspection_token
        inspect.assert_called_once_with(TARGET, "Govee_H617A_1234", token=token)
        window._on_inspection_finished(GattInspection(TARGET, token=token))
        assert not window.strip_check_report.isHidden()
        assert window.save_report_button.isHidden()

        window._ble._device = SimpleNamespace(address=TARGET, name="Govee_H617A_1234")
        window._ble._driver = GoveeH617ADriver()
        window._ble_events.on_connected_changed(True, TARGET)
        check = Mock(return_value=10)
        monkeypatch.setattr(window._ble, "check_primary_colour", check)
        window.strip_check_button.click()
        check.assert_called_once_with(TARGET)
        assert window.strip_check_yes.isHidden()
        window._strip_check.operation_finished(BleOperationResult(10, True, "success"))
        assert not window.strip_check_yes.isHidden()
        assert window.strip_check_report.isHidden()
        window.strip_check_yes.click()
        assert not window.strip_check_report.isHidden()
        assert window.strip_check_status.text() == window._tr("strip_check.colour_changed")

        window._ble._driver = ZenggeMiniRGBDriver()
        window.strip_check_button.click()
        assert window.strip_check_status.text() == window._tr("strip_check.manual_question")
        window.strip_check_no.click()
        assert window._strip_check._method == "user_manual"
        assert window.strip_check_status.text() == window._tr("strip_check.no_change")
        check.assert_called_once_with(TARGET)
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()
