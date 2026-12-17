import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import ble as module
from app.ble import BleController, ConnectionLostError


@pytest.mark.parametrize("dropped", ["primary", "extra"])
def test_diagnostics_survives_winrt_session_closing(dropped):
    class Client:
        reads = 0

        def __init__(self, closing):
            self.closing = closing

        @property
        def is_connected(self):
            self.reads += 1
            if self.closing:
                raise OSError(None, "The object invoked has disconnected from its clients.", None, -2147417848)
            return True

    controller = BleController.__new__(BleController)
    controller._client = primary = Client(dropped == "primary")
    controller._device = SimpleNamespace(name="Primary", address="AA")
    controller._driver = controller._write_characteristic = None
    controller._write_characteristics = []
    extra = Client(dropped == "extra")
    controller._mirror_connections = [SimpleNamespace(client=extra, device=SimpleNamespace(name="Extra"), address="BB")]

    report = controller.diagnostics_snapshot()

    assert report["connected"] is (dropped != "primary")
    assert [item["connected"] for item in report["strips"]] == [dropped != "primary", dropped != "extra"]
    assert [item["address"] for item in report["strips"]] == ["AA", "BB"]
    assert primary.reads == extra.reads == 1


def test_write_retry_never_moves_to_a_replacement_connection():
    controller = BleController.__new__(BleController)
    replacement = SimpleNamespace(write_gatt_char=AsyncMock())

    async def fail_and_replace(*args, **kwargs):
        controller._client = replacement
        raise OSError("connection lost")

    original = SimpleNamespace(write_gatt_char=AsyncMock(side_effect=fail_and_replace))
    controller._client = original
    characteristic = SimpleNamespace(properties=["write-without-response"], uuid="fff3")
    error = asyncio.run(controller._write_to_characteristic(characteristic, b"old frame"))
    assert isinstance(error, ConnectionLostError)
    original.write_gatt_char.assert_awaited_once()
    replacement.write_gatt_char.assert_not_awaited()


@pytest.mark.parametrize("cancel_while_waiting", [False, True])
def test_reconnect_waits_for_commands_and_respects_stop(cancel_while_waiting):
    async def scenario():
        controller = BleController.__new__(BleController)
        controller._operation_lock = asyncio.Lock()
        controller._shutdown_started = False
        controller._manual_disconnect_requested = False
        controller._reconnect_delay = lambda attempt: 0
        controller._client = SimpleNamespace(is_connected=True)
        controller._connect = AsyncMock()
        controller._restore_state_after_reconnect = AsyncMock()
        for name in ("reconnect_scheduled", "status_changed", "reconnect_succeeded"):
            setattr(controller, name, SimpleNamespace(emit=lambda *args: None))
        await controller._operation_lock.acquire()
        task = asyncio.create_task(controller._reconnect("AA"))
        try:
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            controller._connect.assert_not_awaited()
            controller._manual_disconnect_requested = cancel_while_waiting
            controller._operation_lock.release()
            await asyncio.wait_for(task, timeout=1)
            if cancel_while_waiting:
                controller._connect.assert_not_awaited()
                controller._restore_state_after_reconnect.assert_not_awaited()
            else:
                controller._connect.assert_awaited_once_with("AA", from_reconnect=True)
                controller._restore_state_after_reconnect.assert_awaited_once()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_disconnect_requested_during_connect_closes_the_late_connection():
    async def scenario():
        controller = BleController.__new__(BleController)
        controller._disconnect = AsyncMock()
        controller._scan_driver_hints = {}
        controller._shutdown_started = False
        controller._manual_disconnect_requested = False
        controller._client = None
        client = SimpleNamespace(disconnect=AsyncMock())

        async def establish(*args, **kwargs):
            controller._manual_disconnect_requested = True
            return SimpleNamespace(client=client)

        controller._establish_connection = establish
        with pytest.raises(asyncio.CancelledError):
            await controller._connect("AA")
        client.disconnect.assert_awaited_once()
        assert controller._client is None
        assert controller._manual_disconnect_requested

    asyncio.run(scenario())


@pytest.mark.parametrize("error", [OSError("adapter gone"), asyncio.CancelledError()])
def test_failed_or_cancelled_connection_releases_the_client(monkeypatch, error):
    controller = BleController.__new__(BleController)
    controller._last_scan_results = []
    device = SimpleNamespace(name="strip", address="AA")
    client = SimpleNamespace(connect=AsyncMock(side_effect=error), disconnect=AsyncMock())
    monkeypatch.setattr(module, "BleakScanner", SimpleNamespace(
        find_device_by_address=AsyncMock(return_value=device)
    ))
    monkeypatch.setattr(module, "BleakClient", lambda *args, **kwargs: client)
    with pytest.raises(type(error)):
        asyncio.run(controller._establish_connection("AA", None))
    client.disconnect.assert_awaited_once()


def test_connection_loss_is_not_reported_as_a_protocol_mismatch():
    controller = BleController.__new__(BleController)
    controller._client = SimpleNamespace(is_connected=True)
    characteristic = SimpleNamespace(uuid="fff3")
    controller._write_characteristic = characteristic
    controller._ordered_write_candidates = lambda: [characteristic]
    controller._write_to_characteristic = AsyncMock(return_value=ConnectionLostError("lost"))
    with pytest.raises(ConnectionLostError):
        asyncio.run(controller._write(b"frame", "color", stream=True))


def test_failed_service_lookup_closes_the_link_and_keeps_the_original_error(monkeypatch):
    class Client:
        connect = AsyncMock()
        disconnect = AsyncMock(side_effect=OSError("cleanup"))

        @property
        def services(self):
            raise OSError("services unavailable")

    client = Client()
    controller = BleController.__new__(BleController)
    controller._last_scan_results = []
    device = SimpleNamespace(name="strip", address="AA")
    monkeypatch.setattr(module, "BleakScanner", SimpleNamespace(find_device_by_address=AsyncMock(return_value=device)))
    monkeypatch.setattr(module, "BleakClient", lambda *args, **kwargs: client)
    with pytest.raises(OSError, match="services unavailable"):
        asyncio.run(controller._establish_connection("AA", None))
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize("when", ["initialising", "restoring"])
def test_a_second_drop_during_reconnect_retries_instead_of_claiming_success(when):
    async def scenario():
        controller = BleController.__new__(BleController)
        controller._operation_lock = asyncio.Lock()
        controller._shutdown_started = controller._manual_disconnect_requested = False
        controller._ble_history = []
        controller._reconnect_delay = lambda attempt: 0
        attempts, successes = [], []
        controller.reconnect_scheduled = SimpleNamespace(emit=lambda *args: None)
        controller.status_changed = SimpleNamespace(emit=lambda *args: None)
        controller.reconnect_succeeded = SimpleNamespace(emit=lambda address: successes.append(len(attempts)))

        async def connect(address, *, from_reconnect):
            attempts.append(address)
            controller._client = SimpleNamespace(is_connected=True)
            if len(attempts) == 1 and when == "initialising":
                controller._client = None

        async def restore():
            assert controller._client is not None
            if len(attempts) == 1 and when == "restoring":
                controller._client = None

        controller._connect = connect
        controller._restore_state_after_reconnect = restore
        await controller._reconnect("AA")
        assert attempts == ["AA", "AA"]
        assert successes == [2]

    asyncio.run(scenario())


def test_disposed_winrt_link_triggers_reconnect_before_writing():
    class Client:
        @property
        def is_connected(self):
            raise OSError("disposed")

    controller = BleController.__new__(BleController)
    controller._client = Client()
    controller._ble_history = []
    controller._write_characteristic = object()
    retries = []
    controller._start_reconnect_after_connection_loss = lambda: retries.append(True)
    with pytest.raises(ConnectionLostError):
        asyncio.run(controller._write(b"rgb", "colour", stream=True))
    assert retries == [True]


@pytest.mark.parametrize("fallback", [False, True])
def test_late_write_completion_cannot_confirm_a_lost_connection(fallback):
    controller = BleController.__new__(BleController)
    controller._client = object()

    async def write(characteristic, payload, response, **kwargs):
        if fallback and not response:
            return OSError("requires response")
        controller._client = None
        return None

    controller._write_attempt = write
    characteristic = SimpleNamespace(properties=["write-without-response"])
    result = asyncio.run(controller._write_to_characteristic(characteristic, b"colour"))
    assert isinstance(result, ConnectionLostError)


def test_notification_setup_cannot_block_the_command_lock_indefinitely(monkeypatch):
    controller = BleController.__new__(BleController)
    controller._ble_history = []
    controller._driver = SimpleNamespace(state_notify_uuids=["fff4"])
    characteristic = SimpleNamespace(uuid="fff4", properties=["notify"])
    service = SimpleNamespace(characteristics=[characteristic])

    async def stuck(*args):
        await asyncio.Event().wait()

    client = SimpleNamespace(services=[service], start_notify=AsyncMock(side_effect=stuck))
    controller._client = client
    monkeypatch.setattr(module, "WRITE_TIMEOUT_SECONDS", 0.02)
    assert not asyncio.run(asyncio.wait_for(controller._listen_for_state(client), 1))
    client.start_notify.assert_awaited_once()
    assert controller._ble_history[-1]["event"] == "state_listen_failed"


def test_switch_ignores_a_disconnect_callback_during_mirror_teardown():
    controller = BleController.__new__(BleController)
    controller._shutdown_started = controller._manual_disconnect_requested = False
    controller._reconnect_task = None
    controller._mirror_connections = []
    controller._client = client = SimpleNamespace(disconnect=AsyncMock())
    controller.connected_changed = controller.status_changed = SimpleNamespace(emit=lambda *args: None)
    retries = []
    controller._start_reconnect_after_connection_loss = lambda: retries.append(True)
    controller._disconnect_all_mirrors = AsyncMock(side_effect=lambda: controller._on_unexpected_disconnect(client))
    asyncio.run(controller._disconnect())
    assert not retries
    client.disconnect.assert_awaited_once()
