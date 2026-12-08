"""A strip's own white LED, where it has one, instead of white mixed from RGB.

Only the LEDnet family (Triones, Magic Home BLE) says whether it has one: the
model number in its state answer. The frames follow led-ble and flux_led; no
such strip has been run by LumaBLE, so the slider says it is experimental.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.ble import BleController
from app.ble_drivers import lednet_classic
from app.ble_drivers.base import DeviceState
from app.ble_drivers.bledom import BledomDriver
from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.ble_drivers.magic_home import MagicHomeDriver
from app.ble_drivers.triones import TrionesDriver

TRIONES_NOTIFY = "0000ffd4-0000-1000-8000-00805f9b34fb"
TRIONES_WRITE = "0000ffd9-0000-1000-8000-00805f9b34fb"


def _answer(model, *, rgb=(0, 0, 0), white=0, power=0x23, pattern=0x41):
    return bytes((0x66, model, power, pattern, 0x21, 0x0A, *rgb, white, 0x01, 0x99))


def _answered(driver_type, frame):
    driver = driver_type()
    state = driver.read_state(frame, DeviceState())
    return driver, state


def test_the_model_number_says_whether_there_is_a_white_led_and_how_it_works():
    assert lednet_classic.white_kind(_answer(0x04)) == lednet_classic.WHITE_ALONGSIDE
    for model in (0x10, 0x15, 0x54, 0xE3):
        assert lednet_classic.white_kind(_answer(model)) == lednet_classic.WHITE_INSTEAD
    # A model led-ble does not know counts only if it reports some white.
    assert lednet_classic.white_kind(_answer(0x33, white=10)) == lednet_classic.WHITE_INSTEAD
    assert lednet_classic.white_kind(_answer(0x33)) is None
    assert lednet_classic.white_kind(b"\x66\x04") is None


@pytest.mark.parametrize("driver_type", [TrionesDriver, MagicHomeDriver])
def test_a_strip_without_one_keeps_its_colour_command_and_shows_no_slider(driver_type):
    driver = driver_type()
    plain = driver.color_payloads(10, 20, 30)
    assert plain == [bytes.fromhex("56 0a 14 1e 00 f0 aa")]
    assert not driver.has_white_channel() and driver.white_payloads(50) == []
    driver, state = _answered(driver_type, _answer(0x33, rgb=(10, 20, 30)))
    assert not driver.has_white_channel()
    assert state.white is None
    assert driver.color_payloads(10, 20, 30) == plain


@pytest.mark.parametrize("driver_type", [TrionesDriver, MagicHomeDriver])
def test_white_instead_of_colour(driver_type):
    driver, _state = _answered(driver_type, _answer(0x54, rgb=(255, 0, 0)))
    assert driver.has_white_channel() and not driver.white_mixes_with_color()
    driver.remember_brightness(50)
    # 40 % white at 50 % brightness: 255 * 0.4 * 0.5 = 51, white only.
    assert driver.white_payloads(40) == [bytes.fromhex("56 00 00 00 33 0f aa")]
    # A colour goes back to colour only, which puts the white out.
    assert driver.color_payloads(255, 0, 0) == [bytes.fromhex("56 80 00 00 00 f0 aa")]


@pytest.mark.parametrize("driver_type", [TrionesDriver, MagicHomeDriver])
def test_white_alongside_the_colour(driver_type):
    driver, _state = _answered(driver_type, _answer(0x04))
    assert driver.white_mixes_with_color()
    driver.color_payloads(255, 0, 0)
    assert driver.white_payloads(100) == [bytes.fromhex("56 ff 00 00 ff 00 aa")]
    # The white stays on under the next colour.
    assert driver.color_payloads(0, 255, 0) == [bytes.fromhex("56 00 ff 00 ff 00 aa")]
    driver.white_payloads(0)
    assert driver.color_payloads(0, 255, 0) == [bytes.fromhex("56 00 ff 00 00 f0 aa")]


def test_a_strip_showing_its_white_reports_no_colour():
    _driver, state = _answered(TrionesDriver, _answer(0x54, white=0x80))
    assert state.rgb is None and state.white == 0x80
    _driver, state = _answered(TrionesDriver, _answer(0x04, rgb=(9, 9, 9), white=0x80))
    assert state.rgb == (9, 9, 9) and state.white == 0x80


def test_other_families_have_no_white_led_to_offer():
    for driver in (BledomDriver(), GoveeH617ADriver()):
        assert not driver.has_white_channel() and driver.white_payloads(50) == []


# -- The controller --------------------------------------------------------


class _Strip:
    def __init__(self, answer):
        self.answer = answer
        self.is_connected = True
        self.written = []
        self.listener = None
        self.write_characteristic = SimpleNamespace(uuid=TRIONES_WRITE, properties=["write-without-response"])
        self.services = [SimpleNamespace(uuid="svc", characteristics=[
            SimpleNamespace(uuid=TRIONES_NOTIFY, properties=["notify"]), self.write_characteristic])]

    async def start_notify(self, characteristic, callback):
        self.listener = (characteristic, callback)

    async def write_gatt_char(self, _characteristic, payload, response=False):
        self.written.append(bytes(payload))
        if bytes(payload) == lednet_classic.STATE_QUERY and self.listener is not None:
            characteristic, callback = self.listener
            asyncio.get_running_loop().call_later(0.05, callback, characteristic, bytearray(self.answer))


def _connect(answer, *, from_reconnect=False, brightness=100):
    strip = _Strip(answer)

    async def scenario():
        controller = BleController()
        states, white = [], []
        controller.device_state_read.connect(states.append)
        controller.white_channel_changed.connect(white.append)
        try:
            controller._last_brightness = brightness
            connection = SimpleNamespace(
                client=strip, device=SimpleNamespace(address="AA", name="Triones-1"), driver=TrionesDriver(),
                write_characteristic=strip.write_characteristic, write_characteristics=[],
            )
            controller._establish_connection = AsyncMock(return_value=connection)
            await controller._connect("AA", from_reconnect=from_reconnect)
            return controller, states, white
        finally:
            task = controller._keepalive_task
            if task is not None:
                task.cancel()
            controller._client = None
            controller.shutdown()

    return asyncio.run(scenario())


def test_connecting_learns_the_white_led_and_reads_its_level():
    controller, states, white = _connect(_answer(0x54, white=0x80))
    assert white == [True]
    assert states[0].white == 50 and states[0].rgb is None
    assert controller._last_white == 50


def test_a_strip_without_one_says_so_too():
    _controller, states, white = _connect(_answer(0x33, rgb=(1, 2, 3)))
    assert white == [False]
    assert states[0].white is None


def test_after_a_reconnect_the_white_led_is_still_known():
    controller, states, white = _connect(_answer(0x54, white=0x80), from_reconnect=True)
    assert states == [] and white == [True]
    assert controller._last_white == 0  # the app's own state, which it puts back


def _bare(driver):
    controller = BleController.__new__(BleController)
    controller._driver = driver
    controller._client = SimpleNamespace(is_connected=True)
    controller._write_characteristic = SimpleNamespace(uuid=TRIONES_WRITE)
    controller._write_many = AsyncMock()
    controller._fan_out = AsyncMock()
    controller._current_effect_code = 0x26
    controller._zone_output = None
    controller._last_white = 0
    controller.status_changed = MagicMock()
    return controller


def test_lighting_the_white_led_ends_any_effect_and_reaches_the_group():
    driver, _state = _answered(TrionesDriver, _answer(0x54))
    controller = _bare(driver)
    asyncio.run(controller._set_white(40))
    assert controller._write_many.await_args.args[0] == [bytes.fromhex("56 00 00 00 66 0f aa")]
    assert controller._current_effect_code == 0
    build = controller._fan_out.await_args.args[0]
    # A strip in the group without a white LED gets grey instead.
    other = BledomDriver()
    assert build(other) == other.color_payloads(102, 102, 102)
    assert build(driver) == driver.white_payloads(40)


def test_a_colour_puts_the_white_out_where_it_cannot_stay_on():
    driver, _state = _answered(TrionesDriver, _answer(0x54))
    controller = _bare(driver)
    controller._last_white = 70
    asyncio.run(controller._set_color(255, 0, 0))
    assert controller._last_white == 0
    mixing, _state = _answered(TrionesDriver, _answer(0x04))
    controller = _bare(mixing)
    controller._last_white = 70
    asyncio.run(controller._set_color(255, 0, 0))
    assert controller._last_white == 70


# -- The window ------------------------------------------------------------


def test_the_slider_appears_only_for_a_strip_with_a_white_led(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        app.processEvents()
        assert not window.white_slider.isVisible()
        kind = {"has": True, "mixes": False}
        sent = []
        monkeypatch.setattr(window._ble, "has_white_channel", lambda: kind["has"])
        monkeypatch.setattr(window._ble, "white_mixes_with_color", lambda: kind["mixes"])
        monkeypatch.setattr(window._ble, "set_white", lambda value: sent.append(("white", value)))
        monkeypatch.setattr(window._ble, "set_color_fade", lambda *args: sent.append(("colour", *args)))
        monkeypatch.setattr(window._ble, "set_static_color", lambda *args: sent.append(("colour", *args)))
        window._is_connected = True
        window._show_white_channel(True)
        app.processEvents()
        assert window.white_slider.isVisible()
        assert window._slider_labels["slider.white_led"].isVisible()

        window.white_slider.setValue(35)
        window._white_debounce.stop()
        window._apply_white()
        assert sent[-1] == ("white", 35)
        assert window.white_value.text() == "35%"

        window._apply_current_color()
        assert sent[-1][0] == "colour"
        assert window.white_slider.value() == 0, "a colour put the white out on this strip"
        kind["mixes"] = True
        with window._suppress_signals():
            window.white_slider.setValue(20)
        window._apply_current_color()
        assert window.white_slider.value() == 20

        window._reflect_device_state(DeviceState(white=64))
        assert window.white_slider.value() == 64 and window.white_value.text() == "64%"

        window._ble.connected_changed.emit(False, "")
        app.processEvents()
        assert not window.white_slider.isVisible()
        window._is_connected = True  # connected again, to a strip without one
        kind["has"] = False
        window.white_slider.setValue(50)
        window._white_debounce.stop()
        window._apply_white()
        assert sent[-1][0] == "colour"  # nothing sent to a strip without one
    finally:
        window._is_connected = False
        window.close()
        window.deleteLater()
        app.processEvents()


# -- Keeping the white through brightness, power and reconnects -------------


def _white_command(payload):
    return payload[0] == 0x56 and payload[5] in (0x0F, 0x00)


def _sent(controller):
    return [payload for call in controller._write_many.await_args_list for payload in call.args[0]]


def _lit(model, white=40, effect=0):
    driver, _state = _answered(TrionesDriver, _answer(model))
    controller = _bare(driver)
    controller._last_white = white
    controller._current_effect_code = effect
    controller._last_red, controller._last_green, controller._last_blue = 255, 0, 0
    controller._last_brightness = 100
    controller._mirror_connections = []
    return controller


def test_dimming_a_strip_that_shows_its_white_dims_the_white():
    controller = _lit(0x54)
    asyncio.run(controller._set_brightness(50))
    # 40 % white at 50 %: 51, white only; never the red the strip is not showing.
    assert _sent(controller) == [bytes.fromhex("56 00 00 00 33 0f aa")]


def test_power_on_lights_the_white_again_and_not_the_colour():
    controller = _lit(0x54)
    asyncio.run(controller._set_power(True))
    sent = _sent(controller)
    assert sent[-1] == bytes.fromhex("56 00 00 00 66 0f aa")
    assert bytes.fromhex("56 ff 00 00 00 f0 aa") not in sent


def test_a_reconnected_strip_gets_the_white_beside_its_colour_back():
    # A new link means a new driver, which has never been told about the white.
    controller = _lit(0x04)
    asyncio.run(controller._set_power(True))
    assert _sent(controller)[-1] == bytes.fromhex("56 ff 00 00 66 00 aa")


def test_a_colour_change_does_not_light_the_white_on_its_way_out():
    controller = _lit(0x54, white=70)
    asyncio.run(controller._set_static_color(0, 0, 255, 100))
    sent = _sent(controller)
    assert not any(_white_command(payload) for payload in sent), sent
    assert sent[-1] == bytes.fromhex("56 00 00 ff 00 f0 aa")


@pytest.mark.parametrize("with_speed", [True, False])
def test_an_effect_puts_out_a_white_that_cannot_stay_on(with_speed):
    controller = _lit(0x54, white=70)
    controller._write = AsyncMock()
    if with_speed:
        asyncio.run(controller._set_effect_with_speed(0x26, 80))
    else:
        asyncio.run(controller._set_effect(0x26))
    assert controller._last_white == 0
    asyncio.run(controller._set_power(True))
    assert not any(_white_command(payload) for payload in _sent(controller))


def test_the_window_dims_the_white_and_an_effect_puts_it_out(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        sent = []
        monkeypatch.setattr(window._ble, "has_white_channel", lambda: True)
        monkeypatch.setattr(window._ble, "white_mixes_with_color", lambda: False)
        monkeypatch.setattr(window._ble, "set_brightness", lambda value: sent.append(("brightness", value)))
        monkeypatch.setattr(window._ble, "set_color_fade", lambda *args: sent.append(("colour", *args)))
        monkeypatch.setattr(window._ble, "set_static_color", lambda *args: sent.append(("colour", *args)))
        monkeypatch.setattr(window._ble, "set_effect_with_speed", lambda *args: sent.append(("effect", *args)))
        monkeypatch.setattr(window._ble, "set_effect", lambda *args: sent.append(("effect", *args)))
        window._is_connected = True
        with window._suppress_signals():
            window.white_slider.setValue(60)

        window.brightness_slider.setValue(30)
        window._color_apply_debounce.stop()
        window._apply_queued_color_update()
        assert sent == [("brightness", 30)]
        assert window.white_slider.value() == 60, "dimming put the white out"

        index = next(i for i in range(window.effect_combo.count()) if window.effect_combo.itemData(i))
        with window._suppress_signals():
            window.effect_combo.setCurrentIndex(index)
        window._color_ctrl.apply_selected_effect()
        assert sent[-1][0] == "effect"
        assert window.white_slider.value() == 0 and window.white_value.text() == "0%"
    finally:
        window._is_connected = False
        window.close()
        window.deleteLater()
        app.processEvents()
