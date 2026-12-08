"""Reading the strip's state back instead of trusting what the app last sent.

The H617A frames below were read from the real strip on 2026-11-24: once after
LumaBLE set them, once after the Govee phone app set green at 40 %. The LEDnet
frames follow the published protocol; LumaBLE has no such strip to check them on.
"""

from __future__ import annotations

import asyncio
from functools import reduce
from operator import xor
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import app.ble as ble_module
from app.ble import BleController
from app.ble_drivers import DRIVERS
from app.ble_drivers.base import DeviceState
from app.ble_drivers.govee_h617a import (
    GOVEE_ANSWER_UUID,
    GOVEE_CONTROL_UUID,
    SMOOTH_RAINBOW_CODE,
    GoveeH617ADriver,
)
from app.ble_drivers.govee_h617a_scenes import SCENE_RECORDINGS
from app.ble_drivers.magic_home import MagicHomeDriver
from app.ble_drivers.triones import TrionesDriver

GREEN_AT_40_FROM_THE_PHONE = [
    "aa 01 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 aa",
    "aa 04 28 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 86",
    "aa 05 15 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 ba",
    "aa a5 01 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 95",
    "aa a5 02 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 96",
    "aa a5 03 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 97",
    "aa a5 04 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 90",
    "aa a5 05 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 91",
]
HALVES_BLUE_AND_GREEN = [
    "aa a5 01 64 00 00 ff 64 00 00 ff 64 00 00 ff 00 00 00 00 95",
    "aa a5 02 64 00 00 ff 64 00 00 ff 64 00 00 ff 00 00 00 00 96",
    "aa a5 03 64 00 00 ff 64 00 ff 00 64 00 ff 00 00 00 00 00 97",
    "aa a5 04 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 90",
    "aa a5 05 64 00 ff 00 64 00 ff 00 64 00 ff 00 00 00 00 00 91",
]
RAINBOW_WAVE_RUNNING = "aa 05 04 16 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 bd"
SWITCHED_OFF = "aa 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 ab"
COMMAND_ECHO = "33 05 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 36"


def _read(driver, frames, state=None):
    state = state or DeviceState()
    for frame in frames:
        state = driver.read_state(bytes.fromhex(frame), state) or state
    return state


def _govee_answer(kind, *data):
    frame = bytes((0xAA, kind, *data)).ljust(19, b"\x00")
    return frame + bytes((reduce(xor, frame),))


# -- What the drivers make of an answer ------------------------------------


def test_the_h617a_reads_the_colour_the_phone_app_left_on_it():
    driver = GoveeH617ADriver()
    state = _read(driver, GREEN_AT_40_FROM_THE_PHONE)
    assert state.power is True
    assert state.brightness == 40
    assert state.effect_code == 0
    assert state.rgb == (0, 255, 0)
    assert driver.state_complete(state)
    # Not before the last of the five segment answers.
    assert not driver.state_complete(_read(driver, GREEN_AT_40_FROM_THE_PHONE[:-1]))


def test_a_strip_in_two_colours_is_not_reported_as_one():
    state = _read(GoveeH617ADriver(), HALVES_BLUE_AND_GREEN)
    assert state.rgb is None
    assert state.segment_colors == ((0, 0, 255),) * 7 + ((0, 255, 0),) * 8


def test_a_running_scene_is_named_by_the_effect_that_starts_it():
    driver = GoveeH617ADriver()
    assert driver.read_state(bytes.fromhex(RAINBOW_WAVE_RUNNING), DeviceState()).effect_code == 0xCB
    for code, key, _recording in SCENE_RECORDINGS:
        last = driver.effect_sequence(code).frames[-1]
        answer = _govee_answer(0x05, 0x04, last[3], last[4])
        assert driver.read_state(answer, DeviceState()).effect_code == code, key
    # Something the app did not start and has no name for is left unnamed.
    assert driver.read_state(_govee_answer(0x05, 0x0A), DeviceState()).effect_code is None


def test_the_h617a_ignores_echoes_and_damaged_frames():
    driver = GoveeH617ADriver()
    assert driver.read_state(bytes.fromhex(COMMAND_ECHO), DeviceState()) is None
    damaged = bytearray(bytes.fromhex(SWITCHED_OFF))
    damaged[2] = 1  # the checksum no longer adds up
    assert driver.read_state(bytes(damaged), DeviceState()) is None
    assert _govee_answer(0x01, 0x00) == bytes.fromhex(SWITCHED_OFF)


def test_asking_the_h617a_changes_nothing_on_it():
    driver = GoveeH617ADriver()
    questions = driver.state_query_payloads()
    assert [q[:2] for q in questions] == [b"\xaa\x01", b"\xaa\x04", b"\xaa\x05"] + [b"\xaa\xa5"] * 5
    assert all(driver.is_state_query(q) for q in questions)
    assert not driver.is_state_query(driver.color_payloads(1, 2, 3)[0])
    assert driver.state_notify_uuids == (GOVEE_ANSWER_UUID,)


def _lednet(power, pattern, rgb, white=0):
    return bytes((0x66, 0x04, power, pattern, 0x21, 0x0A, *rgb, white, 0x01, 0x99))


@pytest.mark.parametrize("driver_type", [TrionesDriver, MagicHomeDriver])
def test_lednet_controllers_report_power_colour_effect_and_white(driver_type):
    driver = driver_type()
    on = driver.read_state(_lednet(0x23, 0x41, (10, 20, 30), white=200), DeviceState())
    assert (on.power, on.effect_code, on.rgb, on.white) == (True, 0, (10, 20, 30), 200)
    assert driver.read_state(_lednet(0x24, 0x61, (0, 0, 0)), DeviceState()).power is False
    assert driver.read_state(_lednet(0x23, 0x26, (0, 0, 0)), DeviceState()).effect_code == 0x26
    assert driver.read_state(_lednet(0x23, 0x62, (0, 0, 0)), DeviceState()).effect_code is None  # music
    assert driver.read_state(b"\x66\x04\x23", DeviceState()) is None
    assert driver.read_state(_lednet(0x99, 0x41, (0, 0, 0)), DeviceState()) is None


@pytest.mark.parametrize("driver_type", [TrionesDriver, MagicHomeDriver])
def test_lednet_controllers_are_asked_while_idle_only_once_they_have_answered(driver_type):
    driver = driver_type()
    assert driver.keepalive_payload() is None
    driver.read_state(_lednet(0x23, 0x41, (1, 2, 3)), DeviceState())
    assert driver.keepalive_payload() == b"\xef\x01\x77"
    driver.reset_runtime_state()
    assert driver.keepalive_payload() is None


def test_strips_that_cannot_answer_keep_working_as_before():
    readers = {driver.id for driver in DRIVERS if driver.state_notify_uuids}
    assert readers == {"govee_h617a", "triones", "magic_home", "govee_ble"}
    for driver in DRIVERS:
        if driver.id not in readers:
            assert driver.state_query_payloads() == []
            assert driver.read_state(bytes.fromhex(SWITCHED_OFF), DeviceState()) is None


# -- The controller --------------------------------------------------------


class _FakeStrip:
    """A link to a strip that answers questions the way the driver expects, a
    moment later (the real H617A takes about a third of a second)."""

    ANSWER_DELAY = 0.15

    def __init__(self, answers, *, notify_uuid=GOVEE_ANSWER_UUID, write_uuid=GOVEE_CONTROL_UUID):
        self.answers = answers
        self.is_connected = True
        self.written = []
        self._listener = None
        self.write_characteristic = SimpleNamespace(uuid=write_uuid, properties=["write-without-response"])
        self.services = [
            SimpleNamespace(
                uuid="service",
                characteristics=[
                    SimpleNamespace(uuid=notify_uuid, properties=["notify", "read"]),
                    self.write_characteristic,
                ],
            )
        ]

    async def start_notify(self, characteristic, callback):
        self._listener = (characteristic, callback)

    async def write_gatt_char(self, _characteristic, payload, response=False):
        self.written.append(bytes(payload))
        answer = self.answers(bytes(payload))
        if answer is not None and self._listener is not None:
            characteristic, callback = self._listener
            for frame in answer if isinstance(answer, list) else [answer]:
                asyncio.get_running_loop().call_later(self.ANSWER_DELAY, callback, characteristic, bytearray(frame))


def _h617a_answers(frames):
    by_question = {}
    questions = GoveeH617ADriver().state_query_payloads()
    for question in questions:
        by_question[question] = [bytes.fromhex(f) for f in frames if bytes.fromhex(f)[:2] == question[:2]
                                 and (question[1] != 0xA5 or bytes.fromhex(f)[2] == question[2])]
    return lambda payload: by_question.get(payload)


def _connect(controller, strip, driver, *, from_reconnect=False):
    connection = SimpleNamespace(
        client=strip,
        device=SimpleNamespace(address="AA:BB:CC:DD:EE:01", name="Govee_H617A_2B29"),
        driver=driver,
        write_characteristic=strip.write_characteristic,
        write_characteristics=[],
    )
    controller._establish_connection = AsyncMock(return_value=connection)
    return controller._connect("AA:BB:CC:DD:EE:01", from_reconnect=from_reconnect)


def _run_connected(scenario):
    async def wrapper():
        controller = BleController()
        seen = []
        controller.device_state_read.connect(seen.append)
        try:
            await scenario(controller)
        finally:
            task = controller._keepalive_task
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            controller._client = None
            controller.shutdown()
        return controller, seen

    return asyncio.run(wrapper())


def test_connecting_shows_what_the_strip_shows_and_writes_nothing_but_questions():
    strip = _FakeStrip(_h617a_answers(GREEN_AT_40_FROM_THE_PHONE))
    driver = GoveeH617ADriver()

    async def scenario(controller):
        await _connect(controller, strip, driver)

    controller, seen = _run_connected(scenario)
    assert len(seen) == 1
    state = seen[0]
    assert (state.power, state.brightness, state.rgb, state.effect_code) == (True, 40, (0, 255, 0), 0)
    assert controller._desired_power_on is True
    assert controller._last_brightness == 40
    assert (controller._last_red, controller._last_green, controller._last_blue) == (0, 255, 0)
    assert strip.written == driver.state_query_payloads()


def test_after_a_reconnect_the_app_puts_its_own_state_back_instead():
    strip = _FakeStrip(_h617a_answers(GREEN_AT_40_FROM_THE_PHONE))

    async def scenario(controller):
        controller._desired_power_on = False
        controller._last_brightness = 70
        await _connect(controller, strip, GoveeH617ADriver(), from_reconnect=True)

    controller, seen = _run_connected(scenario)
    # Asked (that is how it learns what the strip has), but nothing taken.
    assert strip.written == GoveeH617ADriver().state_query_payloads()
    assert seen == []
    assert controller._desired_power_on is False
    assert controller._last_brightness == 70


def test_a_running_scene_is_shown_and_the_app_colour_is_kept():
    frames = [*GREEN_AT_40_FROM_THE_PHONE[:2], RAINBOW_WAVE_RUNNING, *GREEN_AT_40_FROM_THE_PHONE[3:]]
    strip = _FakeStrip(_h617a_answers(frames))

    async def scenario(controller):
        controller._last_red, controller._last_green, controller._last_blue = (9, 8, 7)
        await _connect(controller, strip, GoveeH617ADriver())

    controller, seen = _run_connected(scenario)
    assert seen[0].effect_code == 0xCB
    assert seen[0].rgb is None
    assert controller._current_effect_code == 0xCB
    assert (controller._last_red, controller._last_green, controller._last_blue) == (9, 8, 7)


def test_a_strip_that_never_answers_still_connects(monkeypatch):
    monkeypatch.setattr(ble_module, "STATE_READ_TIMEOUT_SECONDS", 0.05)
    strip = _FakeStrip(lambda _payload: None)
    connected = []

    async def scenario(controller):
        controller.connected_changed.connect(lambda ok, _address: connected.append(ok))
        await _connect(controller, strip, GoveeH617ADriver())

    controller, seen = _run_connected(scenario)
    assert connected == [True]
    assert seen == []
    assert controller._state_reading is None


def _bare_controller(driver, strip):
    controller = BleController.__new__(BleController)
    controller._shutdown_started = False
    controller._operation_lock = asyncio.Lock()
    controller._link_activity = {}
    controller._client = strip
    controller._driver = driver
    controller._write_characteristic = strip.write_characteristic
    controller._mirror_connections = []
    controller._desired_power_on = True
    controller._last_brightness = 100
    controller._last_red, controller._last_green, controller._last_blue = (255, 0, 0)
    controller._current_effect_code = 0
    controller._state_reading = None
    controller._command_generation = 0
    controller._poll_generation = -1
    controller._state_refresh_pending = False
    controller._ble_history = []
    controller.device_state_read = MagicMock()
    controller.status_changed = MagicMock()
    controller._submit = lambda coroutine, **_kwargs: asyncio.ensure_future(coroutine)
    return controller


def test_switched_off_with_the_remote_while_connected_shows_as_off():
    answers = {"off": False}

    def strip_answers(payload):
        frames = list(GREEN_AT_40_FROM_THE_PHONE)
        if answers["off"]:
            frames[0] = SWITCHED_OFF
        return _h617a_answers(frames)(payload)

    strip = _FakeStrip(strip_answers)
    driver = GoveeH617ADriver()
    controller = _bare_controller(driver, strip)

    async def scenario():
        await controller._listen_for_state(strip)
        # The idle link's question, answered while the strip is still on: nothing to do.
        await controller._write_attempt(strip.write_characteristic, driver.keepalive_payload(), False)
        await asyncio.sleep(0.01)
        quiet = controller.device_state_read.emit.call_count
        answers["off"] = True
        await controller._write_attempt(strip.write_characteristic, driver.keepalive_payload(), False)
        for _ in range(100):
            await asyncio.sleep(0.02)
            if controller.device_state_read.emit.call_count:
                break
        return quiet

    controller._last_brightness = 40
    controller._last_red, controller._last_green, controller._last_blue = (0, 255, 0)
    quiet = asyncio.run(scenario())
    assert quiet == 0
    state = controller.device_state_read.emit.call_args.args[0]
    assert state.power is False
    assert controller._desired_power_on is False


def test_an_answer_overtaken_by_a_command_is_not_believed():
    strip = _FakeStrip(lambda payload: None)
    driver = GoveeH617ADriver()
    controller = _bare_controller(driver, strip)

    async def scenario():
        await controller._listen_for_state(strip)
        await controller._write_attempt(strip.write_characteristic, driver.keepalive_payload(), False)
        # The user switches the strip on just before the old "off" answer lands.
        await controller._write_attempt(strip.write_characteristic, driver.power_payloads(True)[0], False)
        controller._on_state_frame(strip, bytes.fromhex(SWITCHED_OFF))
        await asyncio.sleep(0.05)
        # Asked here: leaving asyncio.run cancels a refresh and clears the flag.
        return controller._state_refresh_pending

    refreshing = asyncio.run(scenario())
    controller.device_state_read.emit.assert_not_called()
    assert controller._desired_power_on is True
    assert not refreshing, "the stale answer started a new reading"


def test_a_dimmed_colour_read_back_from_a_lednet_strip_is_understood():
    driver = TrionesDriver()
    strip = _FakeStrip(lambda payload: None, notify_uuid="0000ffd4-0000-1000-8000-00805f9b34fb")
    controller = _bare_controller(driver, strip)
    driver.remember_brightness(50)
    controller._last_brightness = 50
    # What the app itself sent, red at half brightness: nothing has changed.
    same = driver.read_state(_lednet(0x23, 0x41, (128, 0, 0)), DeviceState())
    assert not controller._state_differs(same)
    controller._adopt_device_state(same)
    state = controller.device_state_read.emit.call_args.args[0]
    assert (state.rgb, state.brightness) == ((255, 0, 0), None)
    # Green from the remote: the colour itself, at full brightness.
    other = driver.read_state(_lednet(0x23, 0x41, (0, 255, 0)), DeviceState())
    assert controller._state_differs(other)
    controller._adopt_device_state(other)
    state = controller.device_state_read.emit.call_args.args[0]
    assert (state.rgb, state.brightness) == ((0, 255, 0), 100)
    assert controller._last_brightness == 100
    assert driver.color_payloads(0, 255, 0) == [bytes((0x56, 0, 255, 0, 0, 0xF0, 0xAA))]


def test_the_rainbow_the_app_plays_itself_is_not_mistaken_for_a_plain_colour():
    driver = GoveeH617ADriver()
    controller = _bare_controller(driver, _FakeStrip(lambda payload: None))
    controller._current_effect_code = SMOOTH_RAINBOW_CODE
    colour = _read(driver, GREEN_AT_40_FROM_THE_PHONE)
    controller._last_brightness = 40
    assert not controller._state_differs(colour)
    controller._adopt_device_state(colour)
    assert controller._current_effect_code == SMOOTH_RAINBOW_CODE
    assert controller.device_state_read.emit.call_args.args[0].effect_code is None


# -- The window ------------------------------------------------------------


def test_the_window_shows_the_strip_state_without_sending_it_back(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        sent = []
        for name in ("set_power", "set_color_fade", "set_static_color", "set_brightness", "set_effect"):
            monkeypatch.setattr(window._ble, name, lambda *args, _n=name, **kwargs: sent.append(_n))
        window._ble._driver = GoveeH617ADriver()
        window._is_connected = True
        window._refresh_effect_names()
        with window._suppress_signals():
            window.power_button.setChecked(False)
        window._settings.setdefault("last_state", {})["power"] = False
        window._reflect_device_state(DeviceState(power=True, brightness=40, rgb=(0, 255, 0), effect_code=0))
        app.processEvents()
        assert window.power_button.isChecked()
        assert (window.red_slider.value(), window.green_slider.value(), window.blue_slider.value()) == (0, 255, 0)
        assert window.brightness_slider.value() == 40
        # The numbers beside the sliders say the same, though their signals were held.
        assert (window.red_value.text(), window.green_value.text(), window.blue_value.text()) == ("0", "255", "0")
        assert window.brightness_value.text() == "40%"
        assert window.effect_combo.currentData() == 0
        window._reflect_device_state(DeviceState(effect_code=0xCB))
        app.processEvents()
        assert window.effect_combo.currentData() == 0xCB
        for timer in (window._color_apply_debounce, window._effect_debounce):
            assert not timer.isActive()
        assert sent == []
        assert window._settings["last_state"]["power"] is True
    finally:
        window._is_connected = False
        window.close()
        window.deleteLater()
        app.processEvents()
