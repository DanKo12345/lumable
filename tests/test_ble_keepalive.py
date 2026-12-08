"""Links to controllers that close idle connections are kept alive.

A Govee H617A drops a link that carries nothing for ten seconds; the app saw it
as "connected, reconnecting, connected" on a loop. These run the real keepalive
loop against fake links, with the interval shortened to keep them quick.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.ble import BleController
from app.ble_drivers.bledom import BledomDriver
from app.ble_drivers.govee_h617a import GoveeH617ADriver

QUERY = bytes.fromhex("aa010000000000000000000000000000000000ab")
INTERVAL = 0.05


class _FastH617A(GoveeH617ADriver):
    keepalive_interval_seconds = INTERVAL


def _controller(driver=None):
    controller = BleController.__new__(BleController)
    controller._shutdown_started = False
    controller._operation_lock = asyncio.Lock()
    controller._link_activity = {}
    controller._keepalive_task = None
    controller._client = SimpleNamespace(is_connected=True)
    controller._write_characteristic = SimpleNamespace(uuid="control")
    controller._driver = driver or _FastH617A()
    controller._mirror_connections = []
    controller._write_attempt = AsyncMock(return_value=None)
    return controller


def _keepalives(controller, client=None):
    return [
        call for call in controller._write_attempt.await_args_list
        if call.args[1] == QUERY and (client is None or call.kwargs.get("client") is client)
    ]


async def _run_for(controller, seconds):
    controller._ensure_keepalive()
    await asyncio.sleep(seconds)
    task = controller._keepalive_task
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_the_h617a_names_its_power_query_as_the_keepalive():
    driver = GoveeH617ADriver()
    assert driver.keepalive_payload() == QUERY
    # Well inside the ten seconds the strip waits before closing the link.
    assert 0 < driver.keepalive_interval_seconds <= 3
    assert BledomDriver().keepalive_payload() is None
    assert BledomDriver().keepalive_interval_seconds is None


def test_an_idle_link_hears_from_the_app_before_the_strip_gives_up():
    controller = _controller()
    asyncio.run(_run_for(controller, INTERVAL * 6))
    sent = _keepalives(controller, controller._client)
    assert len(sent) >= 3
    assert all(call.args[0] is controller._write_characteristic and call.args[2] is False for call in sent)


def test_a_link_that_is_already_busy_is_left_alone():
    controller = _controller()

    async def scenario():
        async def traffic():
            while True:
                controller._note_link_activity(controller._client)
                await asyncio.sleep(INTERVAL / 5)

        busy = asyncio.ensure_future(traffic())
        await _run_for(controller, INTERVAL * 6)
        busy.cancel()
        await asyncio.gather(busy, return_exceptions=True)

    asyncio.run(scenario())
    assert not _keepalives(controller)


def test_a_keepalive_never_lands_between_the_fragments_of_an_upload():
    controller = _controller()
    during = []

    async def scenario():
        async def upload():
            async with controller._operation_lock:
                await asyncio.sleep(INTERVAL * 4)
                during.append(len(_keepalives(controller)))

        uploading = asyncio.ensure_future(upload())
        await _run_for(controller, INTERVAL * 7)
        await uploading

    asyncio.run(scenario())
    assert during == [0]
    assert _keepalives(controller)


def test_an_extra_strip_in_a_group_is_kept_alive_too():
    controller = _controller(driver=BledomDriver())
    extra = SimpleNamespace(
        client=SimpleNamespace(is_connected=True), write_characteristic=SimpleNamespace(uuid="extra"),
        driver=_FastH617A(),
    )
    controller._mirror_connections = [extra]
    asyncio.run(_run_for(controller, INTERVAL * 6))
    assert len(_keepalives(controller, extra.client)) >= 3
    assert not _keepalives(controller, controller._client)


def test_disposed_winrt_link_does_not_stop_keepalives_for_other_links():
    class DisposedClient:
        @property
        def is_connected(self):
            raise OSError(None, "The object invoked has disconnected from its clients.", None, -2147417848)

    controller = _controller()
    controller._client = DisposedClient()
    extra = SimpleNamespace(
        client=SimpleNamespace(is_connected=True), write_characteristic=SimpleNamespace(uuid="extra"),
        driver=_FastH617A(),
    )
    controller._mirror_connections = [extra]
    asyncio.run(_run_for(controller, INTERVAL * 6))
    assert _keepalives(controller, extra.client)
    assert not _keepalives(controller, controller._client)


def test_the_loop_ends_by_itself_when_no_link_needs_it():
    controller = _controller()

    async def scenario():
        controller._ensure_keepalive()
        await asyncio.sleep(INTERVAL)
        controller._client = None
        await asyncio.wait_for(controller._keepalive_task, timeout=2.0)

    asyncio.run(scenario())
    assert not controller._link_activity


def test_connecting_to_an_h617a_starts_the_keepalive():
    async def scenario():
        controller = BleController()
        try:
            client = SimpleNamespace(is_connected=True)
            connection = SimpleNamespace(
                client=client, device=SimpleNamespace(address="AA:BB:CC:DD:EE:01", name="Govee_H617A_2B29"),
                driver=GoveeH617ADriver(), write_characteristic=SimpleNamespace(uuid="control"),
                write_characteristics=[],
            )
            controller._establish_connection = AsyncMock(return_value=connection)
            await controller._connect("AA:BB:CC:DD:EE:01")
            task = controller._keepalive_task
            assert task is not None and not task.done()
            assert id(client) in controller._link_activity
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        finally:
            controller._client = None
            controller.shutdown()

    asyncio.run(scenario())


def test_a_refused_keepalive_is_retried_once_per_interval_not_in_a_loop():
    controller = _controller()
    controller._write_attempt = AsyncMock(return_value=OSError("not answering"))
    asyncio.run(_run_for(controller, INTERVAL * 6))
    # Six intervals, so about six attempts; a loop that spins makes hundreds.
    assert 1 <= len(_keepalives(controller)) <= 10


def test_every_successful_write_counts_as_the_link_being_used():
    controller = _controller()
    client = SimpleNamespace(is_connected=True, write_gatt_char=AsyncMock())
    del controller._write_attempt  # the real one

    asyncio.run(controller._write_attempt(SimpleNamespace(uuid="control"), b"\x33\x01", False, client=client))
    assert id(client) in controller._link_activity


def test_a_command_that_wrote_while_the_keepalive_waited_makes_it_unnecessary():
    controller = _controller()
    after_release = []

    async def scenario():
        async def command():
            async with controller._operation_lock:
                # Long enough for the keepalive to fall due and queue for the lock.
                await asyncio.sleep(INTERVAL * 3)
                controller._note_link_activity(controller._client)

        running = asyncio.ensure_future(command())
        controller._ensure_keepalive()
        await running
        await asyncio.sleep(INTERVAL / 2)
        after_release.append(len(_keepalives(controller)))
        controller._keepalive_task.cancel()
        await asyncio.gather(controller._keepalive_task, return_exceptions=True)

    asyncio.run(scenario())
    assert after_release == [0]
