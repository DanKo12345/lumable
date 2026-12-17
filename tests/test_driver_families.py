"""More controllers from published protocol notes, without touching the ones
that already work: ELK models that take other bytes, the LEDnet family's effect
command, LEDnetWF recognised rather than mis-driven, and other Govee lights.

None of these new models has been run by LumaBLE; each is marked experimental.
The ELK-BLEDOM bytes below are the ones it has always sent.
"""

from __future__ import annotations

import asyncio
from functools import reduce
from operator import xor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import app.ble as ble_module
from app.ble import BleController
from app.ble_drivers import DRIVERS, detect_connected_driver, detect_scan_driver, get_driver_by_id
from app.ble_drivers.base import DeviceState
from app.ble_drivers.bledom import BLEDOM_EFFECTS, BledomDriver, elk_model_for
from app.ble_drivers.govee_ble import GOVEE_CONTROL_UUID, GoveeBleDriver, govee_model
from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.ble_drivers.magic_home import MagicHomeDriver
from app.ble_drivers.triones import TrionesDriver
from app.known_signatures import identify
from app.scan_observations import ScanObservations
from app.support import supported_controllers

FFF0, FFF3 = "0000fff0-0000-1000-8000-00805f9b34fb", "0000fff3-0000-1000-8000-00805f9b34fb"
FFE0, FFE1 = "0000ffe0-0000-1000-8000-00805f9b34fb", "0000ffe1-0000-1000-8000-00805f9b34fb"
FFE5, FFE9 = "0000ffe5-0000-1000-8000-00805f9b34fb", "0000ffe9-0000-1000-8000-00805f9b34fb"


def _services(service, *writes):
    return [
        SimpleNamespace(
            uuid=service,
            characteristics=[SimpleNamespace(uuid=uuid, properties=["write", "write-without-response"]) for uuid in writes],
        )
    ]


def _elk(name):
    driver = BledomDriver()
    driver.configure_for_device(name)
    return driver


# -- ELK ---------------------------------------------------------------------


def test_elk_bledom_keeps_the_bytes_it_has_always_been_sent():
    driver = _elk("ELK-BLEDOM")
    assert not driver.experimental
    assert driver.power_payloads(True) == [bytes.fromhex("7e 00 04 f0 00 01 ff 00 ef"), bytes.fromhex("cc 23 33")]
    assert driver.color_payloads(1, 2, 3) == [bytes.fromhex("7e 00 05 03 01 02 03 00 ef"), bytes.fromhex("56 01 02 03 00 f0 aa")]
    assert driver.brightness_payloads(40)[0] == bytes.fromhex("7e 00 01 28 00 00 00 00 ef")
    assert driver.effect_payload(0x87) == bytes.fromhex("7e 00 03 87 03 00 00 00 ef")
    assert driver.effects == BLEDOM_EFFECTS
    assert driver.greeting() is None
    # Neither does a name it has no profile for, nor no name at all.
    for name in ("", "ELK-BLEDOM   ", "BLEDOM-1234", "ELK-BLE"):
        assert elk_model_for(name) is None, name


def test_elk_models_that_take_other_bytes_get_them_and_are_marked_experimental():
    bledob = _elk("ELK-BLEDOB")
    assert bledob.experimental
    assert bledob.power_payloads(True) == [bytes.fromhex("7e 07 04 ff 00 01 02 01 ef")]
    assert bledob.power_payloads(False) == [bytes.fromhex("7e 07 04 00 00 00 02 01 ef")]
    assert bledob.color_payloads(255, 128, 0) == [bytes.fromhex("7e 07 05 03 ff 80 00 0a ef")]
    assert bledob.brightness_payloads(40) == [bytes.fromhex("7e 04 01 28 01 ff 02 01 ef")]
    assert bledob.effect_payload(0x8A) == bytes.fromhex("7e 07 03 8a 03 ff ff 00 ef")
    assert bledob.speed_payload(30) == bytes.fromhex("7e 07 02 1e 00 00 00 00 ef")
    # The longest name wins: ELK-BLEDOM0E is not ELK-BLEDOM.
    assert elk_model_for("ELK-BLEDOM0E").prefix == "elk-bledom0e"
    assert _elk("ELK-BLEDDM").power_payloads(True) == [bytes.fromhex("7e 04 04 f0 00 01 ff 00 ef")]


def test_jackyled_takes_red_blue_green_and_xrocker_its_own_frame():
    assert _elk("JACKYLED-01").color_payloads(1, 2, 3) == [bytes.fromhex("7e 07 05 03 01 03 02 00 ef")]
    xrocker = _elk("XROCKER-55")
    assert xrocker.power_payloads(True) == [bytes.fromhex("7b ff 04 01 ff ff ff ff bf")]
    assert xrocker.color_payloads(1, 2, 3) == [bytes.fromhex("7b ff 05 03 01 02 03 ff bf")]


def test_melk_gets_its_own_effects_and_greeting():
    melk = _elk("MELK-OA10")
    assert melk.experimental
    assert [effect.code for effect in melk.effects] == [0, 0x10, 0x80, 0x90]
    assert melk.effect_payload(0x10) == bytes.fromhex("7e 05 03 10 06 ff ff 00 ef")
    assert melk.effect_payload(0x87) is None  # an ELK-BLEDOM effect means nothing here
    assert melk.greeting().frames == (bytes.fromhex("7e 07 83"), bytes.fromhex("7e 04 04"))
    assert melk.greeting_switches_off
    assert [effect.code for effect in _elk("MELK-OA21").effects] == [0]
    assert not _elk("ELK-BLEDOM").greeting_switches_off


def test_ledble_is_elk_with_ffe1_and_triones_without():
    elk_gatt = _services(FFE0, FFE1)
    lednet_gatt = _services(FFE5, FFE9)
    # A scan cannot tell them apart; it stays Triones' guess.
    assert isinstance(detect_scan_driver("LEDBLE-4A2B", []), TrionesDriver)
    assert isinstance(detect_connected_driver("LEDBLE-4A2B", elk_gatt, preferred_id="triones"), BledomDriver)
    assert isinstance(detect_connected_driver("LEDBLE-4A2B", lednet_gatt, preferred_id="triones"), TrionesDriver)
    # Without the scan's hint too: the ELK driver is asked first and must say no.
    assert isinstance(detect_connected_driver("LEDBLE-4A2B", lednet_gatt), TrionesDriver)
    assert isinstance(detect_scan_driver("JACKYLED-1", []), BledomDriver)
    assert isinstance(detect_connected_driver("XROCKER-55", elk_gatt), BledomDriver)
    assert not BledomDriver().matches_services("JACKYLED-1", lednet_gatt)


# -- One driver per link -----------------------------------------------------


def _fake_client(services):
    return SimpleNamespace(
        is_connected=True, connect=AsyncMock(), disconnect=AsyncMock(), write_gatt_char=AsyncMock(),
        services=services,
    )


def test_every_strip_gets_its_own_driver_so_a_second_one_changes_nothing_on_the_first(monkeypatch):
    async def scenario():
        controller = BleController()
        try:
            clients = iter([_fake_client(_services(FFF0, FFF3)), _fake_client(_services(FFF0, FFF3))])
            monkeypatch.setattr(ble_module, "BleakClient", lambda *_args, **_kwargs: next(clients))
            names = iter(["ELK-BLEDOB", "ELK-BLEDOM"])

            async def find(address, **_kwargs):
                return SimpleNamespace(address=address, name=next(names))

            monkeypatch.setattr(ble_module.BleakScanner, "find_device_by_address", find)
            first = await controller._establish_connection("AA:00:00:00:00:01", None)
            first.driver.remember_brightness(30)
            second = await controller._establish_connection("AA:00:00:00:00:02", None)
            return first, second
        finally:
            controller.shutdown()

    first, second = asyncio.run(scenario())
    singleton = get_driver_by_id("bledom")
    assert first.driver is not second.driver
    assert singleton not in (first.driver, second.driver)
    # The first strip still speaks its own model's bytes.
    assert first.driver.power_payloads(True) == [bytes.fromhex("7e 07 04 ff 00 01 02 01 ef")]
    assert not second.driver.experimental


def test_melk_hears_its_greeting_first_and_the_app_shows_it_switched_off(monkeypatch):
    monkeypatch.setattr("app.ble_drivers.bledom._MELK_GREETING",
                        ble_module.EffectSequence((bytes.fromhex("7e 07 83"), bytes.fromhex("7e 04 04")), 0.01))
    from app.ble_drivers import bledom

    monkeypatch.setattr(bledom, "ELK_MODELS", tuple(
        model if model.greeting is None else type(model)(**{**{f: getattr(model, f) for f in model.__slots__},
                                                           "greeting": bledom._MELK_GREETING})
        for model in bledom.ELK_MODELS
    ))
    write = SimpleNamespace(uuid=FFF3, properties=["write-without-response"])
    client = SimpleNamespace(is_connected=True, write_gatt_char=AsyncMock(), services=[])
    driver = BledomDriver()
    driver.configure_for_device("MELK-OA10")

    async def scenario(from_reconnect):
        controller = BleController()
        seen = []
        controller.device_state_read.connect(seen.append)
        try:
            connection = SimpleNamespace(
                client=client, device=SimpleNamespace(address="AA", name="MELK-OA10"), driver=driver,
                write_characteristic=write, write_characteristics=[],
            )
            controller._establish_connection = AsyncMock(return_value=connection)
            controller._desired_power_on = True
            await controller._connect("AA", from_reconnect=from_reconnect)
            return seen, controller._desired_power_on
        finally:
            controller._client = None
            controller.shutdown()

    seen, wanted = asyncio.run(scenario(False))
    written = [call.args[1] for call in client.write_gatt_char.await_args_list]
    assert written[:2] == [bytes.fromhex("7e 07 83"), bytes.fromhex("7e 04 04")]
    assert [state.power for state in seen] == [False]
    assert wanted is False
    # After a reconnect the app puts its own state back, so it keeps wanting it on.
    client.write_gatt_char.reset_mock()
    seen, wanted = asyncio.run(scenario(True))
    assert [call.args[1] for call in client.write_gatt_char.await_args_list][:2] == written[:2]
    assert seen == [] and wanted is True


# -- LEDnet ------------------------------------------------------------------


def test_magic_home_effects_now_carry_the_effect_where_the_protocol_wants_it():
    driver = MagicHomeDriver()
    assert driver.effect_payload_with_speed(0x25, 100) == bytes.fromhex("bb 25 01 44")
    assert driver.effect_payload_with_speed(0x25, 0) == bytes.fromhex("bb 25 1f 44")
    assert driver.supports_effect_speed()
    # Triones, the same family, keeps what it sent before.
    assert TrionesDriver().effect_payload(0x26) == bytes.fromhex("bb 26 01 44")


def test_lednetwf_is_named_not_driven_by_the_magic_home_commands():
    name = "LEDnetWF010033D5E1F2"
    gatt = _services("0000ffff-0000-1000-8000-00805f9b34fb", "0000ff01-0000-1000-8000-00805f9b34fb")
    assert detect_scan_driver(name, []) is None
    assert detect_connected_driver(name, gatt, preferred_id="magic_home") is None
    assert not MagicHomeDriver().matches_services(name, _services(FFE5, FFE9))
    # Still Magic Home when the name says so.
    assert isinstance(detect_scan_driver("Magic Home 01", []), MagicHomeDriver)
    advert = "00" + "05" + "aabbccddeeff" + "0033" + "01" * 17
    known = identify({0x5A33: advert})
    assert known is not None and known.display_name == "Zengge LEDnetWF (0x33)"
    assert identify({0x5A33: "0005aabb"}) is None  # too short to carry a product
    assert identify({0x1234: advert}) is None
    assert identify({0x5053: "1f10"}).key == "banlanx_sp630e"


# -- Other Govee lights ------------------------------------------------------


def _govee(name):
    driver = GoveeBleDriver()
    driver.configure_for_device(name)
    return driver


def _checksummed(hex_body):
    body = bytes.fromhex(hex_body).ljust(19, b"\x00")
    return body + bytes((reduce(xor, body),))


def test_other_govee_lights_are_recognised_by_model_but_never_the_h617a():
    assert govee_model("ihoment_H6159_1A2B") == "h6159"
    assert govee_model("GBK_H6110_0001") == "h6110"
    assert govee_model("Govee_H5075_1234") is None  # a thermometer
    assert isinstance(detect_scan_driver("ihoment_H6159_1A2B", []), GoveeBleDriver)
    assert isinstance(detect_scan_driver("Govee_H617A_1234", []), GoveeH617ADriver)
    assert not GoveeBleDriver().matches_scan("Govee_H617A_1234", [])
    gatt = [SimpleNamespace(uuid="svc", characteristics=[SimpleNamespace(uuid=GOVEE_CONTROL_UUID,
                                                                         properties=["write-without-response"])])]
    assert isinstance(detect_connected_driver("Govee_H617A_1234", gatt), GoveeH617ADriver)
    assert get_driver_by_id("govee_ble").experimental


def test_a_one_colour_govee_light_takes_manual_colour_and_a_byte_of_brightness():
    driver = _govee("ihoment_H6159_1A2B")
    assert not driver.segmented
    assert driver.power_payloads(True) == [_checksummed("33 01 01")]
    assert driver.color_payloads(255, 64, 0) == [_checksummed("33 05 02 ff 40 00")]
    assert driver.brightness_payloads(50) == [_checksummed("33 04 80")]
    assert driver.minimum_brightness_percent == 0
    assert driver.read_state(_checksummed("aa 04 80"), DeviceState()).brightness == 50


def test_an_rgbic_govee_light_is_painted_segment_by_segment_like_the_h617a():
    driver = _govee("Govee_H6199_0001")
    assert driver.segmented and _govee("Govee_H6172_ABCD").segmented
    assert driver.color_payloads(0, 0, 255) == [_checksummed("33 05 15 01 00 00 ff 00 00 00 00 00 ff 7f")]
    # The same frame the H617A takes for the whole strip.
    assert driver.color_payloads(0, 0, 255) == GoveeH617ADriver().color_payloads(0, 0, 255)
    assert driver.brightness_payloads(40) == [_checksummed("33 04 28")]
    assert driver.brightness_payloads(0) == [_checksummed("33 04 01")]
    state = driver.read_state(_checksummed("aa 01 01"), DeviceState())
    state = driver.read_state(_checksummed("aa 04 28"), state)
    assert driver.state_complete(state) and (state.power, state.brightness) == (True, 40)
    assert driver.keepalive_payload() == _checksummed("aa 01")


# -- Telling the user --------------------------------------------------------


def test_the_catalog_says_which_families_are_experimental():
    catalog = {entry["id"]: entry for entry in supported_controllers()}
    assert catalog["govee_ble"]["experimental"] is True
    assert not any(catalog[driver_id]["experimental"] for driver_id in ("govee_h617a", "bledom", "triones"))
    from PySide6.QtWidgets import QApplication, QLabel

    from app.widgets.about_overlay import AboutOverlay

    app = QApplication.instance() or QApplication([])
    for family in ("govee_ble", "govee_h617a"):
        row = AboutOverlay._controller_row(catalog[family], "experimental")
        assert row.findChild(QLabel, "aboutFamily").text() == catalog[family]["name"]
        badge = row.findChild(QLabel, "deviceExperimentalBadge")
        assert (badge.text() if badge else "") == ("experimental" if family == "govee_ble" else "")
        row.deleteLater()
    app.processEvents()


def test_connecting_an_experimental_strip_says_so_and_a_proven_one_does_not():
    async def scenario(driver):
        controller = BleController()
        lines = []
        controller.status_changed.connect(lines.append)
        try:
            client = SimpleNamespace(is_connected=True, write_gatt_char=AsyncMock(), services=[])
            connection = SimpleNamespace(
                client=client, device=SimpleNamespace(address="AA", name="x"), driver=driver,
                write_characteristic=SimpleNamespace(uuid=GOVEE_CONTROL_UUID, properties=["write-without-response"]),
                write_characteristics=[],
            )
            controller._establish_connection = AsyncMock(return_value=connection)
            await controller._connect("AA")
            return controller.driver_is_experimental(), [line for line in lines if "experimental_driver" in line]
        finally:
            task = controller._keepalive_task
            if task is not None:
                task.cancel()
            controller._client = None
            controller.shutdown()

    experimental, said = asyncio.run(scenario(_govee("ihoment_H6159_1A2B")))
    assert experimental and len(said) == 1
    experimental, said = asyncio.run(scenario(GoveeH617ADriver()))
    assert not experimental and said == []


def test_scan_marks_only_the_recognised_experimental_models(monkeypatch):
    async def scenario():
        controller = BleController()
        try:
            seen = ScanObservations()
            names = ("ihoment_H6159_1A2B", "Govee_H617A", "ELK-BLEDOM0E", "ELK-BLEDOM")
            for index, name in enumerate(names):
                seen.observe(
                    SimpleNamespace(address=f"02:00:00:00:00:{index:02X}"),
                    SimpleNamespace(local_name=name),
                )
            monkeypatch.setattr(controller, "_listen_for_advertisements", AsyncMock(return_value=seen))
            await controller._scan()
            assert {row["name"]: row["experimental"] for row in controller._last_scan_results} == {
                "ihoment_H6159_1A2B": True,
                "Govee_H617A": False,
                "ELK-BLEDOM0E": True,
                "ELK-BLEDOM": False,
            }
        finally:
            controller.shutdown()

    asyncio.run(scenario())


def test_the_device_card_marks_an_experimental_strip():
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        model = "ihoment_H6159_1A2B"
        experimental = "02:00:00:00:00:01"
        proven = "02:00:00:00:00:02"
        handler = window._ble_events
        handler.populate_devices([
            {"name": model, "address": experimental, "experimental": True},
            {"name": "Govee_H617A", "address": proven, "experimental": False},
        ])
        badge = window.device_primary_experimental
        window.device_combo.setCurrentIndex(handler._index_of_address(experimental))
        assert not badge.isHidden()
        assert not badge.toolTip()
        window.device_combo.setCurrentIndex(handler._index_of_address(proven))
        assert badge.isHidden()

        window._ble._driver = _govee("ihoment_H6159_1A2B")
        window._ble._device = SimpleNamespace(address=experimental, name=model)
        handler.on_connected_changed(True, experimental)
        assert not badge.isHidden()
        assert badge.text() == window._tr("device.experimental")
        assert "Govee (Bluetooth)" in window.device_primary_meta.text()
        assert window.device_picker_experimental.isHidden()
        window._ble._driver = GoveeH617ADriver()
        window._ble._device = SimpleNamespace(address=proven, name="Govee_H617A")
        handler.on_connected_changed(False, "")
        handler.on_connected_changed(True, proven)
        assert badge.isHidden()
    finally:
        window._is_connected = False
        window.close()
        window.deleteLater()
        app.processEvents()


def test_experimental_extra_is_marked_before_and_after_adding(monkeypatch):
    from PySide6.QtWidgets import QApplication, QLabel

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    primary = "02:00:00:00:00:01"
    extra = "02:00:00:00:00:02"
    name = "ihoment_H6159_1A2B"
    try:
        handler = window._ble_events
        window._settings["last_device_address"] = primary
        window._ble._device = SimpleNamespace(address=primary, name="Govee_H617A")
        window._ble._driver = GoveeH617ADriver()
        handler.on_connected_changed(True, primary)
        add = Mock()
        monkeypatch.setattr(window._ble, "add_mirror_device", add)
        handler._mirror_scan_pending = True
        handler.populate_devices([{"name": name, "address": extra, "experimental": True}])
        add.assert_not_called()
        assert not window.device_picker_experimental.isHidden()
        handler.request_add_mirror()
        add.assert_called_once_with(extra)

        window._ble._mirror_connections.append(
            SimpleNamespace(address=extra, driver=_govee(name), device=SimpleNamespace(name=name), client=None)
        )
        handler.refresh_mirror_list([extra])
        assert window.device_picker_experimental.isHidden()
        badge = window.mirror_list_container.findChild(QLabel, "deviceExperimentalBadge")
        assert badge is not None and badge.text() == window._tr("device.experimental")
    finally:
        window._ble._mirror_connections.clear()
        window._is_connected = False
        window.close()
        window.deleteLater()
        app.processEvents()


def test_every_new_driver_is_in_the_registry_once():
    ids = [driver.id for driver in DRIVERS]
    assert ids.count("govee_ble") == 1 and ids[-1] == "govee_ble"
