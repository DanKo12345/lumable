from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.ble import BleController, DeviceConnection
from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.ble_frame_writer import LatestFrameWriter


def test_wait_does_not_cancel_a_frame_or_run_the_pending_frame():
    async def scenario() -> None:
        lane = LatestFrameWriter()
        sent = []
        started = asyncio.Event()
        release = asyncio.Event()

        async def first():
            started.set()
            await release.wait()
            sent.append("first")

        async def waiting():
            sent.append("waiting")

        lane.offer(first)
        await asyncio.wait_for(started.wait(), 1)
        lane.offer(waiting)
        assert not await lane.quiesce(0)
        assert lane.busy() and not sent
        release.set()
        assert await lane.quiesce(1)
        assert sent == ["first"]

    asyncio.run(scenario())


class _Client:
    is_connected = True

    def __init__(self, *, held: bool) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        if not held:
            self.release.set()
        self.sent: list[bytes] = []
        self.active = 0

    async def write_gatt_char(self, _characteristic, payload: bytes, *, response: bool):
        assert self.active == 0, "another write started on the same link"
        self.active += 1
        self.started.set()
        try:
            await self.release.wait()
            self.sent.append(payload)
        finally:
            self.active -= 1


def _links(controller: BleController, *, hold_primary: bool = False):
    driver = GoveeH617ADriver()
    characteristic = SimpleNamespace(uuid="test", properties=["write-without-response"])
    primary = _Client(held=hold_primary)
    slow = _Client(held=not hold_primary)
    controller._client = primary
    controller._write_characteristic = characteristic
    controller._driver = driver
    extra = DeviceConnection(
        "02:00:00:00:00:02", slow, SimpleNamespace(name="slow", address="02:00:00:00:00:02"),
        GoveeH617ADriver(), characteristic,
    )
    controller._mirror_connections = [extra]
    return driver, primary, slow, extra


def test_a_slow_extra_does_not_hold_up_the_primary_and_only_keeps_the_latest():
    async def scenario() -> None:
        controller = BleController()
        driver, primary, slow, extra = _links(controller)
        try:
            await controller._set_color_stream(10, 0, 0)
            await asyncio.wait_for(slow.started.wait(), 1)
            for value in (20, 30, 40):
                await controller._set_color_stream(value, 0, 0)
            assert primary.sent == [driver.color_payloads(value, 0, 0)[0] for value in (10, 20, 30, 40)]
            assert slow.active == 1 and not slow.sent
            slow.release.set()
            # Take the worker after giving it a turn to send the latest colour.
            await asyncio.sleep(0)
            assert await extra.frames.quiesce(1)
            assert slow.sent == [driver.color_payloads(value, 0, 0)[0] for value in (10, 40)]
        finally:
            controller._client = None
            controller._mirror_connections.clear()
            controller.shutdown()

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_extra_gets_new_frames_while_the_primary_is_busy():
    async def scenario() -> None:
        controller = BleController()
        driver, primary, extra_client, extra = _links(controller, hold_primary=True)
        ble_loop = controller._loop
        try:
            controller._loop = asyncio.get_running_loop()
            controller._stream_busy = True
            first = asyncio.create_task(controller._run_serialized(controller._set_color_stream(10, 0, 0), stream=True))
            await asyncio.wait_for(primary.started.wait(), 1)
            await asyncio.wait_for(extra_client.started.wait(), 1)
            token = controller._rgb_stream_token
            for value in (20, 30, 40):
                extra_client.started.clear()
                assert not controller.set_color_stream(value, 0, 0)
                await asyncio.wait_for(extra_client.started.wait(), 1)
            assert not primary.sent
            assert extra_client.sent == [driver.color_payloads(value, 0, 0)[0] for value in (10, 20, 30, 40)]
            primary.release.set()
            await asyncio.wait_for(first, 1)
            controller._offer_mirror_frames(token, (90, 0, 0))
            assert await extra.frames.quiesce(1)
            assert len(extra_client.sent) == 4
        finally:
            controller._loop = ble_loop
            controller._client = None
            controller._mirror_connections.clear()
            controller.shutdown()

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_manual_colour_waits_for_in_flight_mirror_frame_and_discards_the_queued_frame():
    async def scenario() -> None:
        controller = BleController()
        driver, primary, slow, extra = _links(controller)
        try:
            await controller._set_color_stream(10, 0, 0)
            await asyncio.wait_for(slow.started.wait(), 1)
            await controller._set_color_stream(20, 0, 0)

            normal = asyncio.create_task(controller._run_serialized(controller._set_color(30, 0, 0)))
            await asyncio.sleep(0)
            assert not normal.done()
            slow.release.set()
            await asyncio.wait_for(normal, 1)
            assert await extra.frames.quiesce(1)
            assert primary.sent[-1] == driver.color_payloads(30, 0, 0)[0]
            assert slow.sent == [driver.color_payloads(value, 0, 0)[0] for value in (10, 30)]
            assert slow.active == 0
        finally:
            controller._client = None
            controller._mirror_connections.clear()
            controller.shutdown()

    asyncio.run(asyncio.wait_for(scenario(), 2))
