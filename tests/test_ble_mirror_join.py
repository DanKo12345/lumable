import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.ble import BleController, DeviceConnection
from app.ble_drivers.govee_h617a import GoveeH617ADriver

MAIN = "02:00:00:00:00:AA"
EXTRA = "02:00:00:00:00:BB"


def connection(address):
    return DeviceConnection(
        address,
        SimpleNamespace(is_connected=True, disconnect=AsyncMock(), write_gatt_char=AsyncMock()),
        SimpleNamespace(address=address, name="strip"),
        GoveeH617ADriver(),
        SimpleNamespace(uuid="fff3", properties=["write-without-response"]),
    )


@pytest.fixture
def controller():
    ble = BleController()
    main = connection(MAIN)
    ble._client = main.client
    ble._device = main.device
    ble._driver = main.driver
    ble._write_characteristic = main.write_characteristic
    ble._ensure_keepalive = Mock()
    ble._sync_mirror = AsyncMock()
    try:
        yield ble
    finally:
        ble.shutdown()


def test_restore_never_queues_discovery_ahead_of_primary_writes(controller):
    started = threading.Event()
    release = asyncio.Event()
    joined = threading.Event()
    extra = connection(EXTRA)

    async def find(address, hint):
        started.set()
        await release.wait()
        return extra

    async def sync(conn):
        assert conn is extra
        joined.set()

    controller._establish_connection = AsyncMock(side_effect=find)
    controller._sync_mirror = sync
    controller.restore_mirror_device(EXTRA)
    assert started.wait(2)
    controller.restore_mirror_device(EXTRA.lower())
    controller.restore_mirror_device(MAIN.lower())
    try:
        command = controller._run_serialized(controller._set_color_stream(10, 20, 30), stream=True)
        asyncio.run_coroutine_threadsafe(command, controller._loop).result(timeout=2)
        controller._client.write_gatt_char.assert_awaited_once()
        assert not controller.mirror_addresses()
    finally:
        controller._loop.call_soon_threadsafe(release.set)
    assert joined.wait(2)
    assert controller.mirror_addresses() == [EXTRA]
    controller._establish_connection.assert_awaited_once()


@pytest.mark.parametrize("reason", ["removed", "same_address", "closed", "stopping"])
def test_stale_join_neither_publishes_nor_sends_a_command(controller, reason):
    async def scenario():
        extra = connection(EXTRA)
        started = asyncio.Event()
        release = asyncio.Event()

        async def late(*args):
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                pass  # The OS has already finished connecting.
            return extra

        controller._establish_connection = late
        task = asyncio.create_task(controller._add_mirror(EXTRA, controller._client, quiet=True))
        await asyncio.wait_for(started.wait(), 1)
        if reason == "removed":
            controller._mirror_joins.cancel(EXTRA.lower())
        elif reason == "same_address":
            controller._client = connection(MAIN).client
        elif reason == "closed":
            extra.client.is_connected = False
        else:
            controller._manual_disconnect_requested = True
        release.set()
        await asyncio.wait_for(task, 1)
        assert not controller.mirror_addresses()
        controller._sync_mirror.assert_not_awaited()
        extra.client.disconnect.assert_awaited_once()
        extra.client.write_gatt_char.assert_not_awaited()

    asyncio.run(scenario())


def test_remove_while_waiting_for_command_wins_over_pending_attach(controller):
    async def scenario():
        extra = connection(EXTRA)
        established = asyncio.Event()

        async def found(*args):
            established.set()
            return extra

        controller._establish_connection = found
        async with controller._operation_lock:
            task = asyncio.create_task(controller._add_mirror(EXTRA, controller._client))
            await asyncio.wait_for(established.wait(), 1)
            controller.remove_mirror_device(EXTRA.lower())
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        extra.client.disconnect.assert_awaited_once()
        controller._sync_mirror.assert_not_awaited()

    asyncio.run_coroutine_threadsafe(scenario(), controller._loop).result(timeout=3)


def test_immediate_remove_before_discovery_task_starts(controller):
    async def scenario():
        extra = connection(EXTRA)
        release = asyncio.Event()
        removed = asyncio.Event()
        original_remove = controller._remove_mirror

        async def late(*args):
            await release.wait()
            return extra

        async def remove(address):
            await original_remove(address)
            removed.set()

        controller._establish_connection = late
        controller._remove_mirror = remove
        # Both requests arrive before the BLE loop gets its next turn.
        controller.restore_mirror_device(EXTRA)
        controller.remove_mirror_device(EXTRA)
        await asyncio.wait_for(removed.wait(), 1)
        release.set()
        await asyncio.sleep(0)
        assert not controller.mirror_addresses()
        controller._sync_mirror.assert_not_awaited()

    asyncio.run_coroutine_threadsafe(scenario(), controller._loop).result(timeout=3)


def test_primary_reconnect_preserves_live_extra_and_does_not_replay_power(controller):
    async def scenario():
        extra = connection(EXTRA)
        controller._mirror_connections = [extra]
        controller._client = controller._device = None
        controller._establish_connection = AsyncMock(return_value=connection(MAIN))
        controller._greet = AsyncMock()
        controller._listen_for_state = AsyncMock(return_value=False)
        controller._desired_power_on = False
        await controller._reconnect_once(MAIN)
        extra.client.disconnect.assert_not_awaited()
        extra.client.write_gatt_char.assert_not_awaited()
        assert controller.mirror_addresses() == [EXTRA]
        controller._client.write_gatt_char.assert_awaited()
        await controller._set_power(False)
        extra.client.write_gatt_char.assert_awaited_once()
        await controller._disconnect()
        extra.client.disconnect.assert_awaited_once()
        assert not controller.mirror_addresses()

    asyncio.run(scenario())
