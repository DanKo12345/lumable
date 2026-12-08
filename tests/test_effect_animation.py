"""Effects the app plays itself, colour after colour, such as the H617A's
smooth rainbow: the strip has no effect that changes its whole length at once.

These run the real playing loop against a fake link, with the frame interval
shortened to keep them quick.
"""

from __future__ import annotations

import asyncio
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.ble import BleController
from app.ble_drivers.base import EffectAnimation
from app.ble_drivers.bledom import BledomDriver
from app.ble_drivers.govee_h617a import SMOOTH_RAINBOW_CODE, SMOOTH_RAINBOW_CYCLE_SECONDS, GoveeH617ADriver
from app.ble_drivers.triones import TrionesDriver

FRAME = 0.01


class _FastH617A(GoveeH617ADriver):
    def effect_animation(self, code):
        real = super().effect_animation(code)
        return None if real is None else EffectAnimation(real.color_at, FRAME)


def _controller(mirrors=()):
    controller = BleController.__new__(BleController)
    controller._shutdown_started = False
    controller._operation_lock = asyncio.Lock()
    controller._client = SimpleNamespace(is_connected=True)
    controller._write_characteristic = SimpleNamespace(uuid="control")
    controller._driver = _FastH617A()
    controller._mirror_connections = list(mirrors)
    controller._mirror_write_payloads = AsyncMock(return_value=True)
    controller._write_many = AsyncMock(return_value=None)
    controller._fade_seq = 0
    controller._current_effect_code = 0
    controller._zone_output = None
    controller._last_red = controller._last_green = controller._last_blue = 0
    controller.status_changed = MagicMock()
    return controller


def _frames(controller):
    return [call.args[0] for call in controller._write_many.await_args_list]


def test_the_smooth_rainbow_turns_the_whole_strip_round_the_wheel_in_twelve_seconds():
    animation = GoveeH617ADriver().effect_animation(SMOOTH_RAINBOW_CODE)
    assert SMOOTH_RAINBOW_CYCLE_SECONDS == 12.0
    assert animation.color_at(0.0) == animation.color_at(12.0) == (255, 0, 0)
    assert animation.color_at(6.0) == (0, 255, 255)
    # Sent at LumaBLE's streaming rate, each frame a small step from the last.
    assert animation.interval_seconds == 0.07
    steps = [animation.color_at(index * 0.07) for index in range(200)]
    assert max(max(abs(a - b) for a, b in zip(x, y, strict=True)) for x, y in pairwise(steps)) <= 10


def test_only_the_h617a_offers_it_and_other_strips_keep_their_own_effects():
    assert BledomDriver().effect_animation(SMOOTH_RAINBOW_CODE) is None
    assert TrionesDriver().effect_animation(SMOOTH_RAINBOW_CODE) is None
    assert "govee_smooth_rainbow" not in {preset.key for preset in BledomDriver().effects}


def test_choosing_it_plays_colour_after_colour_until_something_else_is_asked():
    controller = _controller()
    assert controller.supports_effect_code(SMOOTH_RAINBOW_CODE)
    assert controller.effect_uses_sequence(SMOOTH_RAINBOW_CODE)

    async def scenario():
        await controller._set_effect(SMOOTH_RAINBOW_CODE)
        await asyncio.sleep(FRAME * 12)
        playing = len(_frames(controller))
        # A colour, a stream or power from the user all move the same counter.
        controller._fade_seq += 1
        await asyncio.sleep(FRAME * 6)
        stopped = len(_frames(controller))
        await asyncio.sleep(FRAME * 6)
        # Checked here: leaving asyncio.run cancels whatever is still running.
        return playing, stopped, len(_frames(controller)), controller._effect_animation_task.done()

    playing, stopped, later, finished = asyncio.run(scenario())
    assert playing >= 5
    assert controller._current_effect_code == SMOOTH_RAINBOW_CODE
    assert stopped == later, "frames kept coming after another command"
    assert finished
    sent = _frames(controller)
    assert len(set(map(tuple, sent))) > 3, "the colour has to move"
    assert all(frames == GoveeH617ADriver().color_payloads(*_rgb(frames)) for frames in sent)


def _rgb(payloads):
    """The colour in a colour command; both drivers here carry it in bytes 4-6."""
    return tuple(payloads[0][4:7])


def test_choosing_it_again_never_leaves_two_rainbows_running():
    # A reconnect or power-on puts the effect back the same way the user chose it.
    controller = _controller()

    async def scenario():
        await controller._set_effect(SMOOTH_RAINBOW_CODE)
        first = controller._effect_animation_task
        await asyncio.sleep(FRAME * 3)
        await controller._set_effect(SMOOTH_RAINBOW_CODE)
        await asyncio.sleep(FRAME * 4)
        second = controller._effect_animation_task
        return first is not second, first.done(), second.done()

    replaced, first_finished, second_finished = asyncio.run(scenario())
    assert replaced
    assert first_finished, "the first rainbow is still writing next to the second"
    assert not second_finished


def test_a_scene_or_static_colour_ends_it():
    controller = _controller()
    controller._write_effect_sequence = AsyncMock()

    async def scenario():
        await controller._set_effect(SMOOTH_RAINBOW_CODE)
        rainbow = controller._effect_animation_task
        await asyncio.sleep(FRAME * 3)
        await controller._set_effect(0xCA)  # Winter
        await asyncio.sleep(FRAME * 4)
        return rainbow.done()

    assert asyncio.run(scenario())
    assert controller._current_effect_code == 0xCA


def test_disconnecting_ends_it_so_the_next_strip_does_not_inherit_it():
    controller = _controller()
    controller._cancel_reconnect = lambda: None
    controller._disconnect_all_mirrors = AsyncMock()

    async def scenario():
        await controller._set_effect(SMOOTH_RAINBOW_CODE)
        rainbow = controller._effect_animation_task
        await asyncio.sleep(FRAME * 3)
        controller._client = None
        await controller._disconnect()
        await asyncio.sleep(FRAME * 4)
        return rainbow.done()

    assert asyncio.run(scenario())


def test_a_strip_of_another_kind_in_the_group_gets_the_same_colours_in_its_own_language():
    elk = SimpleNamespace(driver=BledomDriver(), address="AA:BB")
    controller = _controller(mirrors=[elk])

    async def scenario():
        await controller._set_effect(SMOOTH_RAINBOW_CODE)
        await asyncio.sleep(FRAME * 8)
        controller._fade_seq += 1
        await asyncio.sleep(FRAME * 3)

    asyncio.run(scenario())
    to_elk = [call.args[1] for call in controller._mirror_write_payloads.await_args_list if call.args[0] is elk]
    assert len(to_elk) >= 3
    assert all(payloads == BledomDriver().color_payloads(*_rgb(payloads)) for payloads in to_elk)
    assert len({_rgb(payloads) for payloads in to_elk}) > 1
