from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from itertools import count
from typing import Any

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from PySide6.QtCore import QObject, Qt, Signal

from app.app_info import APP_VERSION
from app.ble_discovery import classify_advertisement
from app.ble_drivers import (
    EFFECTS,
    detect_connected_driver,
    get_driver_by_id,
    is_recognised_only_name,
    probe_driver_candidates,
)
from app.ble_drivers.base import DeviceState, EffectSequence, LedBleDriver, clamp
from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.ble_drivers.zengge_mini_rgb import ZenggeMiniRGBDriver
from app.ble_frame_writer import LatestFrameWriter
from app.ble_mirror_join import MirrorJoins
from app.ble_reliability import WritePacer, classify_disconnect, reconnect_delay
from app.ble_routing import plan_targets, swap_primary
from app.color_fade import color_distance, fade_frames
from app.localization import localization_manager
from app.scan_choices import find_device, normalize_address
from app.scan_observations import ScanObservations
from app.scan_ranking import by_signal
from app.scan_snapshot import (
    AdvertisementRecord,
    ScanSnapshot,
    is_possible_controller,
)

CONNECT_TIMEOUT_SECONDS = 10.0
FIND_DEVICE_TIMEOUT_SECONDS = 8.0
# How long a scan listens. Unchanged from what it always was — what changed is
# that the whole five seconds are now kept rather than summarised by whichever
# advertisement happened to arrive last.
SCAN_SECONDS = 5.0
WRITE_TIMEOUT_SECONDS = 3.0
WRITE_RETRY_ATTEMPTS = 2
WRITE_RETRY_DELAY_SECONDS = 0.12
# Reading the state back: questions are spaced so the controller answers each,
# and an answer that has not come by the deadline is not waited for.
STATE_QUERY_GAP_SECONDS = 0.1
STATE_READ_TIMEOUT_SECONDS = 2.0
# Two readings of one colour can differ by rounding inside the controller.
STATE_COLOR_TOLERANCE = 2
# Reconnect with escalating back-off instead of giving up after a few seconds,
# so a strip that was switched off at the wall for a while still re-pairs when
# it comes back. Delays (seconds) per attempt; the last value repeats.
RECONNECT_ATTEMPTS = 12
# The backoff ladder itself lives in app.ble_reliability; here we only choose how
# much to spread retries so several strips don't reconnect in lockstep.
RECONNECT_JITTER = 0.25

# Smooth colour transitions: number of intermediate frames written when applying
# a new scene, and the minimum jump (per colour channel, or in brightness %) that
# triggers a fade — smaller changes, like nudging a slider, apply instantly.
FADE_STEPS = 7
FADE_MIN_DELTA = 36
FADE_MIN_BRIGHTNESS_DELTA = 6


class ProtocolCompatibilityError(RuntimeError):
    pass


class ConnectionLostError(RuntimeError):
    pass


BLE_OPERATION_ERRORS = (asyncio.TimeoutError, BleakError, ConnectionLostError, OSError, ProtocolCompatibilityError, RuntimeError)
DRIVER_CAPABILITY_ERRORS = (AttributeError, LookupError, NotImplementedError, TypeError, ValueError)

@dataclass
class DeviceConnection:
    """One live BLE controller connection: the client plus the driver and the
    write characteristic(s) chosen for it.

    Each connected controller owns its own driver (different clones speak
    different protocols), so commands are turned into payloads per connection.
    This is the unit a future multi-device list is built from; today there is
    exactly one.
    """

    address: str
    client: BleakClient
    device: BLEDevice
    driver: LedBleDriver
    write_characteristic: BleakGATTCharacteristic
    write_characteristics: list[BleakGATTCharacteristic] = field(default_factory=list)
    preferred_payload_indices: dict = field(default_factory=dict)
    # Pacing is per link: each controller floods on its own connection, so a
    # shared pacer would needlessly serialise writes across strips.
    pacer: WritePacer = field(default_factory=WritePacer)
    frames: LatestFrameWriter = field(default_factory=LatestFrameWriter)
    stream_route: tuple[BleakGATTCharacteristic, bool] | None = None
    state_listening: bool = False


# Outcome codes for a tracked operation.
RESULT_SUCCESS = "success"
RESULT_CANCELLED = "cancelled"
RESULT_UNAVAILABLE = "unavailable"  # nothing was written: no target, or refused
RESULT_BLE_ERROR = "ble_error"
RESULT_SHUTDOWN = "shutdown"

# Returned by a command that found no device to write to. Distinct from None so
# a coroutine that simply returns nothing is not mistaken for a missing target.
NO_TARGET = object()


@dataclass
class _StateReading:
    """Answers gathered for one round of questions to the primary strip."""

    state: DeviceState = field(default_factory=DeviceState)
    done: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class _OperationState:
    """Everything known about one tracked operation, in a single object.

    Kept together so the registry can be emptied in one step: separate
    dictionaries for results, readiness and delivery grew without bound and made
    "exactly once" a matter of thread timing.
    """

    future: Any = None
    # Set once the command holds the serialized section. Before that a cancel
    # can drop it outright; after, cancelling the future would release the lock
    # while a write is still on its way, letting the next command overlap it.
    started: bool = False
    cancel_requested: bool = False
    delivered: bool = False


@dataclass(frozen=True)
class BleOperationResult:
    """How one tracked BLE command ended.

    ``ok`` means the coroutine finished without raising. For a
    write-without-response characteristic that is not an acknowledgement from
    the strip itself — it is the strongest confirmation the BLE stack offers.
    """

    operation_id: int
    ok: bool
    code: str
    message: str = ""


class BleController(QObject):
    status_changed = Signal(str)
    devices_discovered = Signal(list)
    connected_changed = Signal(bool, str)
    # What the primary strip said it shows (a DeviceState), read back from it:
    # once on connecting, and again whenever it changed without the app.
    device_state_read = Signal(object)
    # Whether the strip just connected has a white LED of its own.
    white_channel_changed = Signal(bool)
    error_occurred = Signal(str)
    shutdown_finished = Signal()
    # Carries a BleOperationResult. An object rather than positional arguments so
    # fields can be added later without breaking every receiver.
    operation_finished = Signal(object)
    # Carries a GattInspection: what an unrecognised device exposes.
    inspection_finished = Signal(object)
    # Internal hop that makes delivery queued regardless of the emitting thread.
    _operation_ready = Signal(object)
    mirrors_changed = Signal(list)
    mirror_lost = Signal(str)
    # An extra strip took over as the main one: (address, advertised name).
    primary_changed = Signal(str, str)
    # An unrecognised controller looks like it might be a known driver:
    # (address, driver_id, driver_display_name). Emitted before the unsupported
    # error so the UI can offer to try that driver.
    protocol_candidate_found = Signal(str, str, str)
    # Auto-reconnect progress for the UI: (address, attempt, total, delay_seconds)
    # emitted before each backoff wait, and give-up after the last attempt.
    reconnect_scheduled = Signal(str, int, int, float)
    reconnect_gave_up = Signal(str)
    # The link came back. Distinct from an attempt: a live-sync session wants to
    # know how many times the strip actually dropped out from under it.
    reconnect_succeeded = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._client: BleakClient | None = None
        self._device: BLEDevice | None = None
        self._driver: LedBleDriver | None = None
        self._scan_driver_hints: dict[str, str] = {}
        # What the last scan offered, kept for the report.
        self._last_scan_results: list[dict[str, Any]] = []
        self._write_characteristic: BleakGATTCharacteristic | None = None
        self._write_characteristics: list[BleakGATTCharacteristic] = []
        self._last_red = 88
        self._last_green = 182
        self._last_blue = 255
        self._last_brightness = 100
        self._last_white = 0  # the strip's own white LED, where it has one
        self._current_effect_code = 0
        # Tracks whether the user wants the strip on, so a scene can be restored
        # after an unexpected reconnect (e.g. the strip was power-cycled).
        self._desired_power_on = False
        self._shutdown_started = False
        self._manual_disconnect_requested = False
        self._operation_lock = asyncio.Lock()
        # Tracked operations: automation needs to know whether a command really
        # finished, which the fire-and-forget path cannot tell it.
        self._operation_ids = count(1)
        self._operations: dict[int, _OperationState] = {}
        # One lock over the whole registry: results arrive on the BLE thread
        # while cancels come from the UI thread.
        self._operations_lock = threading.Lock()
        # Queued on purpose: emitting straight from _submit would run the slot
        # before the caller has the id it is meant to match.
        self._operation_ready.connect(self._deliver_operation, Qt.QueuedConnection)
        self._preferred_payload_indices: dict[tuple[str, tuple[tuple[int, ...], ...]], int] = {}
        self._reconnect_task: asyncio.Task | None = None
        self._reconnect_address = ""
        self._ble_history: list[dict[str, str]] = []
        self._last_ble_error = ""
        self._stream_busy = False
        self._rgb_stream_token: object | None = None
        self._screen_zone_generation = 0
        self._zone_output = None
        # When each live link last carried a write, for controllers that close an
        # idle one (see LedBleDriver.keepalive_interval_seconds).
        # Keyed by id(client): a link is identified by its client object, and
        # entries for links that are gone are pruned by the keepalive loop.
        self._link_activity: dict[int, float] = {}
        self._keepalive_task: asyncio.Task | None = None
        # Reading the state back. Every write to the primary that is not a
        # question moves the command count on; an answer is trusted only if no
        # command went out after the question it answers.
        self._state_reading: _StateReading | None = None
        self._command_generation = 0
        self._poll_generation = -1
        self._state_refresh_pending = False
        self._state_listening = False
        # Reliability: keep discrete commands from arriving back-to-back, and
        # remember how long the last session lasted so a flapping link backs off
        # faster than one that dropped after a healthy run.
        self._pacer = WritePacer()
        self._session_started_at: float | None = None
        self._last_session_seconds: float | None = None
        self._last_disconnect_reason = ""
        # Unrecognised-but-plausible LED controllers seen in the last scan, kept
        # so the diagnostics report can list them for adding driver support.
        self._unknown_devices: list[dict[str, str]] = []
        # Everything the last scan saw, filtering included, for a snapshot the
        # user can attach to an issue.
        self._scan_snapshot = ScanSnapshot()
        # Extra controllers driven in mirror with the primary (multi-device).
        # The primary write path is untouched; commands fan out to these too.
        self._mirror_connections: list[DeviceConnection] = []
        # Bumped by every colour/brightness command so an in-flight fade can tell
        # it was superseded and stop (latest target wins, no laggy backlog).
        self._fade_seq = 0

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_forever()
        finally:
            self._drain_pending_tasks()
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            self._loop.close()

    def shutdown(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        if self._client is not None or self._mirror_connections:
            future = asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)
        else:
            future = None
        try:
            if future is not None:
                future.result(timeout=5)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=5)

    def shutdown_async(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True

        if not self._loop.is_running():
            self.shutdown_finished.emit()
            return

        if self._client is None and not self._mirror_connections:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self.shutdown_finished.emit()
            return

        future = asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)

        def _finish(_future) -> None:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self.shutdown_finished.emit()

        future.add_done_callback(_finish)

    def _submit(self, coroutine, *, tracked: bool = False) -> int | None:
        """Queue a BLE command. With ``tracked``, returns an id and reports back.

        Untracked is the historical behaviour: fire and forget, errors surfaced
        through ``error_occurred`` only. Tracked callers get exactly one
        ``operation_finished`` for the id, in every branch below — automation
        cannot confirm a rule as applied without that.

        The result is always delivered through a queued connection, so a slot
        never runs before this call returns and the caller has the id.
        """
        operation_id = next(self._operation_ids) if tracked else None
        if operation_id is not None:
            with self._operations_lock:
                self._operations[operation_id] = _OperationState()

        if self._shutdown_started or not self._loop.is_running():
            coroutine.close()
            self._finish_operation(operation_id, False, RESULT_SHUTDOWN)
            return operation_id

        wrapper = self._run_serialized(coroutine, operation_id)
        try:
            future = asyncio.run_coroutine_threadsafe(wrapper, self._loop)
        except RuntimeError as exc:
            wrapper.close()
            coroutine.close()
            self._finish_operation(operation_id, False, RESULT_UNAVAILABLE, str(exc))
            return operation_id

        if operation_id is not None:
            with self._operations_lock:
                state = self._operations.get(operation_id)
                if state is not None:
                    state.future = future
        future.add_done_callback(lambda done: self._handle_future(done, operation_id))
        return operation_id

    def _finish_operation(
        self, operation_id: int | None, ok: bool, code: str, message: str = ""
    ) -> None:
        """Record and deliver the outcome once. Later calls for the id do nothing.

        The whole check-and-set happens under the lock: the BLE thread's done
        callback and a cancel from the UI thread can arrive together, and
        "exactly once" must not depend on which wins.
        """
        if operation_id is None:
            return
        with self._operations_lock:
            state = self._operations.get(operation_id)
            if state is None or state.delivered:
                return
            state.delivered = True
            if state.cancel_requested and ok:
                # It finished, but the user had already asked us to stop, so the
                # result must not be counted as a rule doing its job.
                ok, code = False, RESULT_CANCELLED
            result = BleOperationResult(
                operation_id=operation_id, ok=ok, code=code, message=message
            )
            self._operations.pop(operation_id, None)
        self._operation_ready.emit(result)

    def _deliver_operation(self, result: object) -> None:
        """Queued slot: runs on this object's thread, after _submit returned."""
        self.operation_finished.emit(result)

    def cancel_operation(self, operation_id: int) -> bool:
        """Ask a tracked operation to stop. False when it is already finished.

        A command still waiting for the command lock is dropped outright. One
        that is already running is asked to stop *cooperatively*: its future is
        left alone so it keeps the lock until the write in progress finishes,
        and the next command therefore starts after it rather than alongside it.
        Nothing already handed to the BLE stack is recalled, and nothing is
        undone.
        """
        with self._operations_lock:
            state = self._operations.get(operation_id)
            if state is None or state.delivered:
                return False
            state.cancel_requested = True
            future = None if state.started else state.future
        if future is not None and future.cancel():
            # It never started, so no done callback will report for it.
            self._finish_operation(operation_id, False, RESULT_CANCELLED)
        return True

    def _mark_operation_started(self, operation_id: int | None) -> None:
        if operation_id is None:
            return
        with self._operations_lock:
            state = self._operations.get(operation_id)
            if state is not None:
                state.started = True

    def is_cancel_requested(self, operation_id: int) -> bool:
        """For multi-step commands: stop before starting the next step."""
        with self._operations_lock:
            state = self._operations.get(operation_id)
            return bool(state is not None and state.cancel_requested)

    async def _run_serialized(self, coroutine, operation_id: int | None = None, *, stream: bool = False):
        coroutine_started = False
        try:
            async with self._operation_lock:
                coroutine_started = True
                self._mark_operation_started(operation_id)
                if not stream:
                    for conn in getattr(self, "_mirror_connections", ()):
                        if isinstance(conn, DeviceConnection):
                            conn.frames.discard()
                return await coroutine
        finally:
            if not coroutine_started:
                coroutine.close()

    def _handle_future(self, future, operation_id: int | None = None) -> None:
        try:
            outcome = future.result()
        except CancelledError:
            self._finish_operation(operation_id, False, RESULT_CANCELLED)
            return
        except BLE_OPERATION_ERRORS as exc:  # pragma: no cover
            message = self._exception_message(exc)
            self._set_last_ble_exception(exc)
            self._finish_operation(operation_id, False, RESULT_BLE_ERROR, message)
            self.error_occurred.emit(message)
            self.status_changed.emit(f"BLE error: {message}")
            return
        except Exception as exc:  # pragma: no cover
            message = self._exception_message(exc)
            self._set_last_ble_exception(exc)
            self._finish_operation(operation_id, False, RESULT_BLE_ERROR, message)
            self.error_occurred.emit(message)
            self.status_changed.emit(f"BLE error: {message}")
            return
        # A command that found no target wrote nothing, so it is not a success —
        # an addressed operation whose strip vanished must not confirm a rule.
        if outcome is NO_TARGET:
            self._finish_operation(operation_id, False, RESULT_UNAVAILABLE)
            return
        self._finish_operation(operation_id, True, RESULT_SUCCESS)

    @staticmethod
    def _exception_message(exc: Exception) -> str:
        message = str(exc).strip()
        if message:
            return message
        return localization_manager.t("error.ble_unknown_detail", error_type=exc.__class__.__name__)

    def _drain_pending_tasks(self) -> None:
        pending = [task for task in asyncio.all_tasks(self._loop) if not task.done()]
        if not pending:
            return
        for task in pending:
            task.cancel()
        self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))

    def scan(self) -> None:
        self.status_changed.emit(localization_manager.status_ble_event("scan_start"))
        self._submit(self._scan())

    def connect_to_address(self, address: str, *, force_driver_id: str | None = None) -> None:
        device = self._device
        if device is not None and device.address == address and self._connection_is_open(self._client):
            self.status_changed.emit(localization_manager.status_ble_event("already_connected", address=address))
            self.connected_changed.emit(True, address)
            return
        self._manual_disconnect_requested = False
        self._request_cancel_reconnect()
        self.status_changed.emit(localization_manager.status_ble_event("connecting", address=address))
        self._submit(self._connect(address, force_driver_id=force_driver_id))

    def disconnect(self) -> None:
        self._manual_disconnect_requested = True
        self._request_cancel_reconnect()
        self._submit(self._disconnect())

    @cached_property
    def _mirror_joins(self) -> MirrorJoins:
        return MirrorJoins()

    def add_mirror_device(self, address: str) -> None:
        """Connect an extra controller driven in mirror with the primary."""
        self._queue_mirror(address, quiet=False)

    def restore_mirror_device(self, address: str) -> None:
        """Reconnect a remembered extra strip after the primary came up.

        Unlike ``add_mirror_device`` a failure here is quiet: a strip that is
        simply switched off must not raise an error dialog on every launch or
        every reconnect — it just stays listed as unavailable.
        """
        self._queue_mirror(address, quiet=True)

    def remove_mirror_device(self, address: str) -> None:
        # Revoke a pending join even if it is already waiting ahead of the
        # removal for a command to finish. A published link is removed in order.
        if not self._shutdown_started and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._mirror_joins.cancel, address)
        self._submit(self._remove_mirror(address))

    def promote_mirror_to_primary(self, address: str, *, keep_old_as_extra: bool = True) -> None:
        """Make an extra strip the main one.

        ``keep_old_as_extra`` (the default) swaps roles: both links stay up and
        the previous main strip keeps following the light as an extra. When it
        is False the previous main strip is disconnected instead, so only the
        new one remains. Either way this is a single queued operation — never a
        swap followed by a separate removal, which would leave a window where a
        light command could reach a strip the user just dropped.
        """
        self._submit(self._promote_mirror(address, keep_old_as_extra=keep_old_as_extra))

    def mirror_addresses(self) -> list[str]:
        return [conn.address for conn in self._mirror_connections]

    def _primary_address(self) -> str:
        return self._device.address if self._device is not None else ""

    # ── addressed writes (target a subset of strips without side effects) ──
    # These deliberately do NOT reuse set_color()/set_power(): those mutate the
    # shared _last_* caches and run power-restore logic. Here we write only to the
    # chosen connections, using each connection's own driver (mixed drivers work),
    # and only sync the primary caches when the primary is among the targets.
    def set_color_for_addresses(self, red: int, green: int, blue: int, addresses: list[str] | None) -> None:
        self._submit(self._set_color_for_addresses(red, green, blue, addresses))

    def set_power_for_addresses(self, enabled: bool, addresses: list[str] | None) -> None:
        self._submit(self._set_power_for_addresses(enabled, addresses))

    def set_brightness_for_addresses(
        self, value: int, addresses: list[str] | None, *, fallback_rgb: tuple[int, int, int] | None = None
    ) -> None:
        self._submit(self._set_brightness_for_addresses(value, addresses, fallback_rgb=fallback_rgb))

    def set_effect_for_addresses(self, code: int, speed: int | None, addresses: list[str] | None) -> None:
        self._submit(self._set_effect_for_addresses(code, speed, addresses))

    # ── tracked variants ───────────────────────────────────────────────
    # Separate methods rather than a flag on the existing ones: the UI and the
    # Local API keep their fire-and-forget contract untouched, and only
    # automation pays for tracking. Each runs the very same coroutine, so no
    # BLE logic is duplicated here.

    def primary_address(self) -> str:
        """Address of the main strip, for a rule that targets it alone."""
        return self._primary_address()

    # One address per tracked operation, deliberately. A tracked call covering
    # several strips would report success as soon as *any* of them accepted the
    # write, hiding a scene that only half applied. Singular targets make each
    # strip its own step, so a mirror that refused becomes a failed step and the
    # scene reports partial instead of done. Callers wanting "all strips" expand
    # that to concrete addresses first.

    @staticmethod
    def _single_target(address: str) -> list[str]:
        if not isinstance(address, str) or not address.strip():
            raise ValueError("a tracked command needs exactly one strip address")
        return [address]

    def set_power_for_address_tracked(self, enabled: bool, address: str) -> int:
        return self._submit(
            self._set_power_for_addresses(enabled, self._single_target(address)), tracked=True
        )

    def set_color_for_address_tracked(self, red: int, green: int, blue: int, address: str) -> int:
        return self._submit(
            self._set_color_for_addresses(red, green, blue, self._single_target(address)),
            tracked=True,
        )

    def set_brightness_for_address_tracked(self, value: int, address: str) -> int:
        return self._submit(
            self._set_brightness_for_addresses(value, self._single_target(address)), tracked=True
        )

    def set_effect_for_address_tracked(self, code: int, speed: int | None, address: str) -> int:
        return self._submit(
            self._set_effect_for_addresses(code, speed, self._single_target(address)), tracked=True
        )

    def set_power(self, enabled: bool, *, restore_state: bool = True) -> None:
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._desired_power_on = bool(enabled)
        self._submit(self._set_power(enabled, restore_state=restore_state))

    def set_color(self, red: int, green: int, blue: int) -> None:
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._last_red = clamp(red, 0, 255)
        self._last_green = clamp(green, 0, 255)
        self._last_blue = clamp(blue, 0, 255)
        self._desired_power_on = True
        self._submit(self._set_color(red, green, blue))

    def set_color_stream(
        self,
        red: int,
        green: int,
        blue: int,
        observer: Callable[[bool], None] | None = None,
    ) -> bool:
        """Fast colour-only write for live streaming (ambient sync, etc.).

        Drops the frame if a previous stream write is still in flight, so the
        slow BLE link never backs up; writes colour only (no brightness, no
        forced delay); and is logged quietly to avoid flooding the session log.

        Returns whether the write was accepted. A dropped frame is not a failed
        one, and callers measuring the link must be able to tell them apart.
        ``observer`` is called exactly once with the outcome of an accepted
        write, on the BLE loop thread.
        """
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        rgb = (clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255))
        if self._stream_busy:
            token = getattr(self, "_rgb_stream_token", None)
            if token is not None and not self._shutdown_started:
                # The primary already has a colour write in flight. Its
                # back-pressure does not apply to the extra strips.
                try:
                    self._loop.call_soon_threadsafe(self._offer_mirror_frames, token, rgb)
                except RuntimeError:
                    pass  # the loop stopped after the frame was offered
            return False
        self._last_red, self._last_green, self._last_blue = rgb
        self._desired_power_on = True
        self._stream_busy = True
        return self._submit_stream(
            self._set_color_stream(self._last_red, self._last_green, self._last_blue),
            observer=observer,
        )

    def supports_screen_zones(self) -> bool:
        return isinstance(self._driver, GoveeH617ADriver) and not self.mirror_addresses()

    def invalidate_screen_zones(self) -> None:
        self._screen_zone_generation += 1

    def _screen_zone_write(self, zones):
        return self._write_screen_zones(
            zones, self._client, self._write_characteristic, self._driver, self._screen_zone_generation
        )

    def set_screen_zones_stream(self, zones, observer: Callable[[bool], None] | None = None) -> bool:
        if self._stream_busy or not self.supports_screen_zones() or self._client is None:
            return False
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._desired_power_on = True
        self._stream_busy = True
        return self._submit_stream(self._screen_zone_write(zones), observer)

    def restore_screen_zones(self, zones) -> None:
        if self.supports_screen_zones() and self._client is not None:
            self._submit(self._write_current_zones(zones))

    def set_manual_zone_colors(self, zones) -> bool:
        if not self.supports_screen_zones() or self._client is None or self._write_characteristic is None:
            return False
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        # The pair the strip should show from now on, whether or not this write
        # gets through: a reconnect restores it instead of an older one.
        self._zone_output = (self._primary_address(), zones)
        self._submit(self._write_current_zones(zones))
        return True

    def has_zone_output(self) -> bool:
        """Whether the main strip is meant to show two halves rather than one colour."""
        saved = getattr(self, "_zone_output", None)
        return saved is not None and self.supports_screen_zones() and self._primary_address() == saved[0]

    async def _write_current_zones(self, zones) -> None:
        # Resolved when the command runs, not when it was queued: a reconnect in
        # between must not turn the write into a silent no-op.
        await self._write_screen_zones(zones, self._client, self._write_characteristic, self._driver, None)

    async def _write_screen_zones(self, zones, client, characteristic, driver, generation: int | None) -> None:
        if (
            (generation is not None and generation != self._screen_zone_generation) or client is not self._client
            or driver is not self._driver or characteristic is not self._write_characteristic
            or not self.supports_screen_zones() or characteristic is None
        ):
            return
        # Recorded before the first packet: a pair cut off half way is still the
        # one this strip should show, and the reconnect that follows restores it.
        self._zone_output = (self._primary_address(), zones)
        # Serialize the pair as one frame. Never retry a half with an older colour.
        for payload in driver.screen_zone_payloads(*zones):
            self._require_open_primary(client)
            error = await self._write_attempt(characteristic, payload, False, client=client)
            if error is not None:
                raise error
        if self.active_effect_uses_sequence():
            self._current_effect_code = 0

    def _submit_stream(self, coroutine, observer: Callable[[bool], None] | None = None) -> bool:
        """Run a streaming write. Returns whether it was accepted.

        The optional observer is the only addition for callers that measure the
        link; without one this behaves exactly as before, which is what every
        other mode relies on.
        """
        if self._shutdown_started or not self._loop.is_running():
            coroutine.close()
            self._stream_busy = False
            return False
        # Streaming frames are best-effort and never tracked: they are replaced
        # by the next frame, so there is nothing for an automation to confirm.
        wrapper = self._run_serialized(coroutine, stream=True)
        try:
            future = asyncio.run_coroutine_threadsafe(wrapper, self._loop)
        except RuntimeError:
            wrapper.close()
            coroutine.close()
            self._stream_busy = False
            return False

        def _done(completed) -> None:
            self._stream_busy = False
            ok = True
            try:
                completed.result()
            except Exception:
                # Streaming frames are best-effort; never spam logs/errors.
                ok = False
            if observer is not None:
                # Exactly once per accepted write, whichever way it ended.
                observer(ok)

        future.add_done_callback(_done)
        return True

    def set_brightness(self, value: int) -> None:
        self._last_brightness = clamp(value, self.minimum_brightness_percent(), 100)
        self._desired_power_on = True
        if self._driver is not None:
            self._driver.remember_brightness(self._last_brightness)
        self._submit(self._set_brightness(self._last_brightness))

    def set_static_color(self, red: int, green: int, blue: int, brightness: int) -> None:
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._last_red = clamp(red, 0, 255)
        self._last_green = clamp(green, 0, 255)
        self._last_blue = clamp(blue, 0, 255)
        self._last_brightness = clamp(brightness, 0, 100)
        self._desired_power_on = True
        if self._driver is not None:
            self._driver.remember_brightness(self._last_brightness)
        self._submit(
            self._set_static_color(
                self._last_red,
                self._last_green,
                self._last_blue,
                self._last_brightness,
            )
        )

    def set_color_fade(self, red: int, green: int, blue: int, brightness: int) -> None:
        """Apply a static colour with a short smooth transition from the current
        colour. Small changes (a slider nudge) snap instantly; bigger scene jumps
        animate. Falls back to an instant apply when the change is tiny.
        """
        red, green, blue = clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255)
        brightness = clamp(brightness, 0, 100)
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        start = (self._last_red, self._last_green, self._last_blue)
        end = (red, green, blue)
        start_brightness = self._last_brightness
        color_jump = color_distance(start, end) >= FADE_MIN_DELTA
        brightness_jump = abs(start_brightness - brightness) >= FADE_MIN_BRIGHTNESS_DELTA
        if not color_jump and not brightness_jump:
            self.set_static_color(red, green, blue, brightness)
            return
        self._last_red, self._last_green, self._last_blue = end
        self._last_brightness = brightness
        self._desired_power_on = True
        if self._driver is not None:
            self._driver.remember_brightness(brightness)
        self._submit(self._fade_to(start, end, start_brightness, brightness, self._fade_seq))

    def set_effect(self, code: int) -> None:
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._desired_power_on = True
        self._submit(self._set_effect(code))

    def set_effect_with_speed(self, code: int, speed: int) -> None:
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._desired_power_on = True
        self._submit(self._set_effect_with_speed(code, speed))

    def set_effect_speed(self, value: int) -> None:
        self._submit(self._set_effect_speed(value))

    def supports_effect_code(self, code: int) -> bool:
        if int(code) == 0:
            return True
        if self._driver is None:
            return True
        return (
            self._effect_sequence(self._driver, int(code)) is not None
            or self._effect_animation(self._driver, int(code)) is not None
            or self._driver.effect_payload(int(code)) is not None
        )

    def supports_effect_brightness(self) -> bool:
        # Repainting RGB to dim a strip would cancel its built-in effect.
        drivers = [self._driver, *(conn.driver for conn in self._mirror_connections)]
        return all(not driver.brightness_via_rgb for driver in drivers if driver is not None)

    def supports_effect_speed(self) -> bool:
        if self._driver is None:
            return True
        return self._driver.supports_effect_speed()

    def minimum_brightness_percent(self) -> int:
        return getattr(self._driver, "minimum_brightness_percent", 0)

    def active_effect_uses_sequence(self) -> bool:
        return self.effect_uses_sequence(getattr(self, "_current_effect_code", 0))

    def effect_uses_sequence(self, code: int) -> bool:
        """Whether the app has to send the effect itself, as an upload or as an
        animation, rather than one command the controller remembers."""
        return self._driver is not None and (
            self._effect_sequence(self._driver, code) is not None
            or self._effect_animation(self._driver, code) is not None
        )

    def active_driver_id(self) -> str:
        """The id of the driver currently bound to the connection ('' if none),
        used to look up static hardware capabilities."""
        return self._driver.id if self._driver is not None else ""

    def _driver_for_address(self, address: str | None) -> LedBleDriver | None:
        """The driver of one connected strip — the primary or a mirror. Each
        controller owns its own driver, so a group can mix protocols."""
        wanted = str(address or "").strip()
        if not wanted:
            return None
        if wanted == self._primary_address():
            return self._driver
        for conn in self._mirror_connections:
            if conn.address == wanted:
                return conn.driver
        return None

    def driver_id_for_address(self, address: str | None) -> str:
        driver = self._driver_for_address(address)
        return driver.id if driver is not None else ""

    def supports_effect_speed_for_address(self, address: str | None) -> bool:
        driver = self._driver_for_address(address)
        if driver is None:
            return True
        try:
            return bool(driver.supports_effect_speed())
        except DRIVER_CAPABILITY_ERRORS:
            return True

    def has_white_channel(self) -> bool:
        """Whether the connected strip said it has a white LED of its own."""
        return bool(self._driver is not None and self._driver.has_white_channel())

    def white_mixes_with_color(self) -> bool:
        return bool(self._driver is not None and self._driver.white_mixes_with_color())

    def set_white(self, level_percent: int) -> None:
        """Light the strip's own white LED, 0-100 % (scaled by brightness)."""
        self._fade_seq = getattr(self, "_fade_seq", 0) + 1
        self._last_white = clamp(level_percent, 0, 100)
        self._desired_power_on = True
        self._submit(self._set_white(self._last_white))

    def driver_is_experimental(self) -> bool:
        """Whether the connected strip is driven from protocol notes alone."""
        return bool(getattr(self._driver, "experimental", False))

    def driver_is_experimental_for_address(self, address: str) -> bool:
        return bool(getattr(self._driver_for_address(address), "experimental", False))

    def effect_presets(self):
        if self._driver is not None and self._driver.effects:
            return self._driver.effects
        return EFFECTS

    @staticmethod
    def _connection_is_open(client) -> bool:
        try:
            return bool(client is not None and client.is_connected)
        except (OSError, BleakError):
            # WinRT can dispose the session before the disconnect callback runs.
            return False

    def diagnostics_snapshot(self) -> dict:
        client = self._client
        driver = self._driver
        device = self._device
        selected = self._write_characteristic
        candidates = self._write_characteristics or ([selected] if selected is not None else [])
        mirrors = tuple(getattr(self, "_mirror_connections", None) or ())
        connected = self._connection_is_open(client)
        return {
            "connected": connected,
            "device": {
                "name": (device.name or "").strip() if device is not None else "",
                "address": device.address if device is not None else "",
                "rssi": getattr(device, "rssi", "") if device is not None else "",
            },
            "driver": {
                "id": driver.id if driver is not None else "",
                "name": driver.display_name if driver is not None else "",
                "transport": getattr(driver, "transport", "") if driver is not None else "",
                "notes": getattr(driver, "protocol_notes", "") if driver is not None else "",
            },
            "write": {
                "selected_uuid": str(selected.uuid) if selected is not None else "",
                "selected_properties": list(selected.properties) if selected is not None else [],
                "candidates": [
                    {
                        "uuid": str(characteristic.uuid),
                        "properties": list(characteristic.properties),
                    }
                    for characteristic in candidates
                    if characteristic is not None
                ],
            },
            "commands": self._driver_command_support(),
            # Every strip the app drives, not just the main one: a report that
            # showed only the primary made multi-strip issues invisible.
            "strips": [
                {
                    "role": "primary",
                    "name": (device.name or "").strip() if device is not None else "",
                    "address": device.address if device is not None else "",
                    "connected": connected,
                }
            ]
            + [
                {
                    "role": "extra",
                    "name": (conn.device.name or "").strip() if conn.device is not None else "",
                    "address": conn.address,
                    "connected": self._connection_is_open(conn.client),
                }
                for conn in mirrors
            ],
            "history": {
                "last_error": getattr(self, "_last_ble_error", ""),
                "last_disconnect_reason": getattr(self, "_last_disconnect_reason", ""),
                "last_session_seconds": getattr(self, "_last_session_seconds", None),
                "last_command": self._last_history_item("command"),
                "events": list(getattr(self, "_ble_history", [])),
            },
            "nearby_unknown": list(getattr(self, "_unknown_devices", [])),
            # Everything the last scan offered, recognised or not. The
            # unrecognised list alone answers "why is my device missing"; it
            # cannot answer "why did it pick that one", because the strips being
            # compared are exactly the ones it leaves out.
            "nearby_scan": list(getattr(self, "_last_scan_results", [])),
        }

    def _record_ble_history(self, event: str, **details: object) -> None:
        history = getattr(self, "_ble_history", None)
        if history is None:
            self._ble_history = []
            history = self._ble_history
        clean_item = {"event": str(event)}
        for key, value in details.items():
            clean_item[str(key)] = str(value).strip()
        history.append(clean_item)
        del history[:-40]

    def _last_history_item(self, event: str) -> dict[str, str]:
        for item in reversed(getattr(self, "_ble_history", [])):
            if item.get("event") == event:
                return dict(item)
        return {}

    # ── read-only compatibility check ──────────────────────────────────
    def inspect_device(self, address: str, name: str = "", *, token: int = 0) -> None:
        """Look at what an unrecognised device offers, without touching it.

        Deliberately not the normal connect path. Nothing is written, no driver
        is chosen, and none of the controller's own state — client, driver,
        write characteristic, colour caches — is touched, so a device we do not
        understand can be examined without its lights changing or a wrong
        protocol being tried on it.
        """
        self._submit(self._inspect_device(address, name, token))

    def check_primary_colour(self, address: str) -> int | None:
        return self._submit(self._check_primary_colour(address), tracked=True)

    @staticmethod
    async def _show_check_colour(send, read, driver, state: DeviceState) -> bool:
        if state.power is not True or state.effect_code != 0 or state.rgb is None or not state.brightness:
            return False
        brightness = state.brightness
        test_level = min(5, brightness)
        red, _, blue = state.rgb
        test_colour = (32, 96, 255) if red >= blue else (255, 88, 16)
        colour_attempted = False
        try:
            if not await send(driver.brightness_payloads(test_level)):
                return False
            dimmed = await read()
            if (
                dimmed is None or dimmed.power is not True or dimmed.brightness != test_level
                or dimmed.effect_code != 0 or dimmed.rgb != state.rgb
            ):
                return False
            colour_attempted = True
            if not await send(driver.color_payloads(*test_colour)):
                return False
            await asyncio.sleep(2.0)
        finally:
            colour_restored = not colour_attempted or await send(driver.color_payloads(*state.rgb))
            brightness_restored = colour_restored and await send(driver.brightness_payloads(brightness))
        return colour_restored and brightness_restored

    async def _check_primary_colour(self, address: str):
        # The working link is captured once; a reconnect must never inherit any
        # of these writes. This check is not routed through the group or scenes.
        client, driver, characteristic = self._client, self._driver, self._write_characteristic
        if (
            normalize_address(address) != normalize_address(self._primary_address())
            or not self._connection_is_open(client) or characteristic is None
            or not isinstance(driver, GoveeH617ADriver) or self.has_zone_output()
            or self._stream_busy or self._playing_itself()
        ):
            return NO_TARGET

        async def send(payloads: list[bytes]) -> bool:
            if not payloads:
                return False
            for payload in payloads:
                if client is not self._client or not self._connection_is_open(client):
                    return False
                if await self._write_attempt(characteristic, payload, False, client=client) is not None:
                    return False
            return True

        state = await self._query_device_state()
        if (
            state is None or not state.segment_brightness or None in state.segment_brightness
            or len(set(state.segment_brightness)) != 1
        ):
            return NO_TARGET
        if not await self._show_check_colour(send, self._query_device_state, driver, state):
            return NO_TARGET
        restored = await self._query_device_state()
        return None if restored == state else NO_TARGET

    async def _inspect_device(self, address: str, name: str = "", token: int = 0):
        from app.scan_snapshot import GattCharacteristic, GattInspection, GattService

        services: list[GattService] = []
        error = ""
        client = None
        try:
            client = BleakClient(address)
            await asyncio.wait_for(client.connect(), timeout=CONNECT_TIMEOUT_SECONDS)
            for service in client.services:
                characteristics = tuple(
                    GattCharacteristic(
                        uuid=str(characteristic.uuid).lower(),
                        properties=tuple(str(prop) for prop in characteristic.properties),
                    )
                    for characteristic in service.characteristics
                )
                services.append(
                    GattService(uuid=str(service.uuid).lower(), characteristics=characteristics)
                )
        except Exception as exc:
            error = self._exception_message(exc)
        finally:
            # Always let go: an inspection that held the link would block the
            # device from being used by anything else, including its own app.
            if client is not None:
                try:
                    await asyncio.wait_for(client.disconnect(), timeout=CONNECT_TIMEOUT_SECONDS)
                except Exception:
                    pass

        inspection = GattInspection(
            address=address, name=name, services=tuple(services), error=error, token=token
        )
        self._scan_snapshot = ScanSnapshot(
            records=self._scan_snapshot.records,
            inspections=(*self._scan_snapshot.inspections, inspection),
            captured_at=self._scan_snapshot.captured_at,
            app_version=self._scan_snapshot.app_version,
            note=self._scan_snapshot.note,
        )
        self.inspection_finished.emit(inspection)
        return None

    def scan_snapshot(self) -> ScanSnapshot:
        """Everything the last scan saw, for export from diagnostics."""
        return self._scan_snapshot

    def _set_last_ble_error(self, message: str) -> None:
        clean_message = self._exception_message(RuntimeError(message)) if message else ""
        self._last_ble_error = clean_message
        if clean_message:
            self._record_ble_history("error", message=clean_message)

    def _set_last_ble_exception(self, exc: Exception) -> None:
        clean_message = self._exception_message(exc)
        self._last_ble_error = clean_message
        if clean_message:
            self._record_ble_history("error", message=clean_message, error_type=exc.__class__.__name__)

    def _clear_last_ble_error(self) -> None:
        self._last_ble_error = ""

    def _driver_command_support(self) -> dict:
        driver = self._driver
        if driver is None:
            return {
                "power": False,
                "color": False,
                "brightness": False,
                "effects": 0,
                "speed": False,
            }
        brightness = False
        speed = False
        try:
            # Asked, not exercised: the old probe built a real 50% payload, and
            # drivers that remember the last brightness would then apply it to
            # the next colour command — so merely rendering the card changed the
            # light.
            brightness = bool(driver.supports_brightness())
        except DRIVER_CAPABILITY_ERRORS:
            brightness = False
        try:
            speed = driver.supports_effect_speed()
        except DRIVER_CAPABILITY_ERRORS:
            speed = False
        return {
            "power": True,
            "color": True,
            "brightness": brightness,
            "effects": len([effect for effect in driver.effects if effect.code != 0]),
            "speed": speed,
        }

    async def _listen_for_advertisements(self) -> ScanObservations:
        """Hear out a whole scan, keeping every advertisement it brings.

        ``discover()`` returned one advertisement per device — the last one —
        and the five seconds of listening produced a single reading each. The
        readings vary by several dB from one moment to the next, so a distant
        strip that happened to send a strong one outranked a close one that did
        not, and no amount of care further down could recover what was never
        kept.

        The scanner is stopped by leaving the block, on every path out of it
        including an exception and a cancellation. A scanner left running holds
        the adapter, and the next scan on a machine whose adapter is already
        busy is the one that finds nothing at all.
        """
        seen = ScanObservations()
        async with BleakScanner(detection_callback=seen.observe):
            await asyncio.sleep(SCAN_SECONDS)
        return seen

    async def _scan(self) -> None:
        # Nothing is decided or announced until the scanner has stopped. A list
        # that reorders itself while advertisements arrive moves the row a
        # person is reaching for, and the reading it reorders on is the noisy
        # single one this exists to stop trusting.
        seen = await self._listen_for_advertisements()
        results: list[dict[str, Any]] = []
        unknown: list[dict[str, Any]] = []
        captured: list[AdvertisementRecord] = []
        self._scan_driver_hints.clear()
        for observed in seen.devices():
            record = observed.record
            captured.append(record)
            handle = observed.handle
            address = str(getattr(handle, "address", "") or observed.address)
            name = record.name or "Unknown BLE Device"
            service_uuids = list(record.service_uuids)
            driver, known = classify_advertisement(record)
            if driver is not None:
                self._scan_driver_hints[address] = driver.id
                results.append(
                    {
                        "name": name,
                        "address": address,
                        "rssi": str(record.rssi if record.rssi is not None else ""),
                        "rssi_samples": observed.rssi_samples,
                        "driver": driver.display_name,
                        "driver_id": driver.id,
                        "supported": True,
                        "experimental": driver.experimental_for_scan(name),
                    }
                )
            elif known is not None or is_possible_controller(record):
                # Judged on the *captured* record, not on `name` above: that one
                # has already been given the "Unknown BLE Device" placeholder,
                # and the old heuristic matched the "ble" in it — which offered
                # every anonymous device in radio range as a possible strip.
                # A device we can name but not drive: the signature is known,
                # the command protocol is not verified. Naming it is far more
                # useful than "unknown device" and far more honest than
                # pretending it works.
                unknown.append(
                    {
                        "name": name,
                        "address": address,
                        "rssi": str(record.rssi if record.rssi is not None else ""),
                        "rssi_samples": observed.rssi_samples,
                        "services": ", ".join(service_uuids) or "-",
                        "supported": False,
                        "known_name": known.display_name if known is not None else "",
                        "known_id": known.key if known is not None else "",
                    }
                )

        # Ordered on the median of everything heard, not on whichever reading
        # arrived last. The trusted group is applied further up, where what this
        # person has chosen is known; here the two lists only need to be in a
        # settled order — the cap below decides which unrecognised devices
        # survive, and deciding that on one noisy reading is how a strip that
        # was in the room fails to appear at all.
        results = by_signal(results)
        unknown = by_signal(unknown)
        self._unknown_devices = unknown[:12]
        self._last_scan_results = results + self._unknown_devices
        # Replaces the previous capture rather than accumulating: a snapshot
        # describes one scan, and a stale device from ten minutes ago in the
        # file would send a driver author chasing hardware that has left.
        self._scan_snapshot = ScanSnapshot(
            records=tuple(captured),
            captured_at=datetime.now().isoformat(timespec="seconds"),
            app_version=APP_VERSION,
        )
        # Surface unknown-but-plausible controllers in the same list so the user
        # can pick one and try to connect; a failed connect yields a full GATT
        # diagnostic that makes adding a driver possible.
        self.devices_discovered.emit(results + self._unknown_devices)
        if results:
            self.status_changed.emit(localization_manager.status_ble_event("scan_finished_found", count=len(results)))
        elif self._unknown_devices:
            self.status_changed.emit(
                localization_manager.status_ble_event("scan_finished_unknown", count=len(self._unknown_devices))
            )
        else:
            self.status_changed.emit(localization_manager.status_ble_event("scan_finished_none"))

    async def _set_power(self, enabled: bool, *, restore_state: bool = True) -> None:
        driver = self._require_driver()
        await self._write_many(
            driver.power_payloads(enabled),
            localization_manager.status_ble_event("power", enabled=enabled),
        )
        await self._fan_out(lambda d: d.power_payloads(enabled))
        if enabled and restore_state:
            await asyncio.sleep(0.12)
            brightness = clamp(self._last_brightness, self.minimum_brightness_percent(), 100)
            brightness_payloads = driver.brightness_payloads(brightness)
            if brightness_payloads:
                await self._write_many(
                    brightness_payloads,
                    localization_manager.status_ble_event("brightness_restore", value=brightness),
                )
            await self._fan_out(lambda d: d.brightness_payloads(self._last_brightness))
            await asyncio.sleep(0.08)
            if self.has_zone_output():
                await self._write_current_zones(self._zone_output[1])
                return
            if self.active_effect_uses_sequence():
                code = self._current_effect_code
                await self._set_effect(code)
                await self._fan_out(
                    lambda d: d.color_payloads(self._last_red, self._last_green, self._last_blue)
                    if self._effect_sequence(d, code) is None else None
                )
                return
            self._zone_output = None
            if self._white_on_its_own(driver):
                await self._write_white_back(
                    driver, localization_manager.status_ble_event("white_set", value=self._last_white)
                )
                return
            await self._write_many(
                driver.color_payloads(self._last_red, self._last_green, self._last_blue),
                localization_manager.status_ble_event(
                    "color_restore",
                    red=self._last_red,
                    green=self._last_green,
                    blue=self._last_blue,
                ),
            )
            await self._fan_out(lambda d: d.color_payloads(self._last_red, self._last_green, self._last_blue))
            if getattr(self, "_last_white", 0) and self._white_kind_of(driver)[1] and not self._current_effect_code:
                # A fresh link's driver no longer knows the white beside the colour.
                await self._write_many(driver.white_payloads(self._last_white), "", quiet=True)

    async def _set_color(self, red: int, green: int, blue: int) -> None:
        driver = self._require_driver()
        await self._write_many(
            driver.color_payloads(red, green, blue),
            localization_manager.status_ble_event("color_set", red=red, green=green, blue=blue),
        )
        self._note_white_after_color(driver)
        self._zone_output = None
        if self.active_effect_uses_sequence():
            self._current_effect_code = 0
        await self._fan_out(lambda d: d.color_payloads(red, green, blue))

    @staticmethod
    def _white_kind_of(driver) -> tuple[bool, bool]:
        """(has a white LED, which mixes with the colour); no for a driver that
        cannot say."""
        try:
            return bool(driver.has_white_channel()), bool(driver.white_mixes_with_color())
        except DRIVER_CAPABILITY_ERRORS:
            return False, False

    def _white_on_its_own(self, driver) -> bool:
        """The strip shows its white LED instead of a colour, and it is lit."""
        has_white, mixes = self._white_kind_of(driver)
        return bool(getattr(self, "_last_white", 0)) and has_white and not mixes and not self._current_effect_code

    async def _write_white_back(self, driver, description: str) -> None:
        """Light the white again as it was: after power-on, a reconnect, or a
        brightness change on a strip that dims the white only with a new command."""
        await self._write_many(driver.white_payloads(self._last_white), description)
        grey = round(self._last_white * 255 / 100)
        await self._fan_out(
            lambda d: d.white_payloads(self._last_white) or d.color_payloads(grey, grey, grey)
        )

    def _colour_ends_white(self) -> None:
        # Before the brightness step of a colour change, or that step would
        # light the white once more on its way out.
        driver = getattr(self, "_driver", None)
        if driver is not None:
            self._note_white_after_color(driver)

    def _note_white_after_color(self, driver) -> None:
        # On a strip that shows its colour or its white, a colour ends the white.
        has_white, mixes = self._white_kind_of(driver)
        if has_white and not mixes:
            self._last_white = 0

    async def _set_white(self, level: int) -> None:
        driver = self._require_driver()
        payloads = driver.white_payloads(level)
        if not payloads:
            return
        self._effect_animation_seq = getattr(self, "_effect_animation_seq", 0) + 1
        self._current_effect_code = 0
        await self._write_many(payloads, localization_manager.status_ble_event("white_set", value=level))
        self._zone_output = None
        # A strip in the group without a white LED gets the nearest it can show.
        grey = round(level * 255 / 100)
        await self._fan_out(lambda d: d.white_payloads(level) or d.color_payloads(grey, grey, grey))

    async def _set_color_stream(self, red: int, green: int, blue: int) -> None:
        # Live frames (screen sync, music, DIY, fades): exempt from pacing — they
        # already self-throttle by dropping frames when a write is in flight.
        driver = self._require_driver()
        token = object()
        if self._mirror_connections:
            self._rgb_stream_token = token
            self._offer_mirror_frames(token, (red, green, blue))
        try:
            await self._write_many(driver.color_payloads(red, green, blue), "", quiet=True, stream=True)
        finally:
            self._rgb_stream_token = None
        self._note_white_after_color(driver)
        self._zone_output = None
        if self.active_effect_uses_sequence():
            self._current_effect_code = 0
    def _offer_mirror_frames(self, token: object, rgb: tuple[int, int, int]) -> None:
        # A callback posted by the UI can arrive after this frame left the
        # command lock. It must not publish once an ordinary command can start.
        if token is not self._rgb_stream_token or self._shutdown_started:
            return
        for conn in self._mirror_connections:
            if isinstance(conn, DeviceConnection):
                conn.frames.offer(lambda conn=conn: self._write_mirror_frame(conn, rgb))

    async def _write_mirror_frame(self, conn: DeviceConnection, rgb: tuple[int, int, int]) -> None:
        if not self._connection_is_open(conn.client):
            return
        try:
            payloads = conn.driver.color_payloads(*rgb)
            if not payloads:
                return
            key = (conn.driver.id, tuple(self._payload_signature(payload) for payload in payloads))
            payload = payloads[conn.preferred_payload_indices.get(key, 0)]
            if conn.stream_route is not None:
                characteristic, response = conn.stream_route
            else:
                characteristic = conn.write_characteristic
                properties = {prop.lower() for prop in characteristic.properties}
                response = "write" in properties and "write-without-response" not in properties
            # Keep the actual link operation in flight until WinRT finishes.
            await conn.client.write_gatt_char(characteristic, payload, response=response)
            self._note_link_activity(conn.client)
        except BLE_OPERATION_ERRORS + DRIVER_CAPABILITY_ERRORS:
            pass

    # ── addressed write implementations ────────────────────────────────
    def _plan_addresses(self, addresses: list[str] | None) -> dict:
        return plan_targets(addresses, self._primary_address(), self.mirror_addresses())

    def _targeted_mirrors(self, plan: dict) -> list[DeviceConnection]:
        chosen = set(plan["mirrors"])
        return [conn for conn in self._mirror_connections if conn.address in chosen]

    def _primary_writable(self, plan: dict) -> bool:
        return bool(plan["primary"]) and self._client is not None and self._write_characteristic is not None

    async def _set_color_for_addresses(self, red: int, green: int, blue: int, addresses: list[str] | None):
        red, green, blue = clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255)
        plan = self._plan_addresses(addresses)
        wrote_primary = False
        wrote_mirror = False
        if self._primary_writable(plan):
            self._effect_animation_seq = getattr(self, "_effect_animation_seq", 0) + 1
            await self._write_many(self._require_driver().color_payloads(red, green, blue), "", quiet=True)
            wrote_primary = True
        for conn in self._targeted_mirrors(plan):
            wrote_mirror |= await self._mirror_write_payloads(
                conn, conn.driver.color_payloads(red, green, blue)
            )
        # Only a write that happened may update the cache: the plan says where
        # the command was aimed, not that anything got there.
        if plan["sync_primary"] and wrote_primary:
            self._last_red, self._last_green, self._last_blue = red, green, blue
            self._zone_output = None
            if self.active_effect_uses_sequence():
                self._current_effect_code = 0
        return None if wrote_primary or wrote_mirror else NO_TARGET

    async def _set_power_for_addresses(self, enabled: bool, addresses: list[str] | None):
        enabled = bool(enabled)
        plan = self._plan_addresses(addresses)
        wrote_primary = False
        wrote_mirror = False
        if self._primary_writable(plan):
            self._effect_animation_seq = getattr(self, "_effect_animation_seq", 0) + 1
            await self._write_many(self._require_driver().power_payloads(enabled), "", quiet=True)
            wrote_primary = True
        for conn in self._targeted_mirrors(plan):
            wrote_mirror |= await self._mirror_write_payloads(
                conn, conn.driver.power_payloads(enabled)
            )
        if plan["sync_primary"] and wrote_primary:
            # Reconnect restores the *desired* power state. Without this an
            # addressed power write to the primary would be undone by the next
            # dropped-link recovery, flipping the strip back against the scene.
            self._desired_power_on = enabled
        return None if wrote_primary or wrote_mirror else NO_TARGET

    async def _set_brightness_for_addresses(
        self, value: int, addresses: list[str] | None, *, fallback_rgb: tuple[int, int, int] | None = None
    ):
        value = clamp(value, 0, 100)
        plan = self._plan_addresses(addresses)
        # Software dimming needs the targeted scene's RGB, which can differ
        # from the primary strip's cached colour.
        red, green, blue = fallback_rgb or (self._last_red, self._last_green, self._last_blue)
        wrote_primary = False
        wrote_mirror = False
        if self._primary_writable(plan):
            driver = self._require_driver()
            payloads = driver.brightness_payloads(value) or driver.color_payloads(red, green, blue)
            await self._write_many(payloads, "", quiet=True)
            wrote_primary = True
        for conn in self._targeted_mirrors(plan):
            payloads = conn.driver.brightness_payloads(value) or conn.driver.color_payloads(red, green, blue)
            wrote_mirror |= await self._mirror_write_payloads(conn, payloads)
        if plan["sync_primary"] and wrote_primary:
            self._last_brightness = max(value, self.minimum_brightness_percent())
        return None if wrote_primary or wrote_mirror else NO_TARGET

    async def _set_effect_for_addresses(self, code: int, speed: int | None, addresses: list[str] | None):
        code = int(code)
        plan = self._plan_addresses(addresses)

        def build(driver) -> bytes | None:
            payload = driver.effect_payload_with_speed(code, speed) if speed is not None else None
            return payload or driver.effect_payload(code)

        wrote_primary = False
        wrote_mirror = False
        if self._primary_writable(plan):
            driver = self._require_driver()
            sequence = self._effect_sequence(driver, code)
            animation = self._effect_animation(driver, code)
            self._effect_animation_seq = getattr(self, "_effect_animation_seq", 0) + 1
            if animation is not None:
                if plan["sync_primary"]:
                    self._start_effect_animation(animation, code)
                    wrote_primary = True
            elif sequence is not None:
                await self._write_effect_sequence(sequence, code)
                wrote_primary = True
            elif (payload := build(driver)) is not None:
                await self._write_many([payload], "", quiet=True)
                wrote_primary = True
        for conn in self._targeted_mirrors(plan):
            sequence = self._effect_sequence(conn.driver, code)
            if sequence is not None:
                try:
                    await self._write_effect_sequence(sequence, code, conn=conn)
                except BLE_OPERATION_ERRORS:
                    continue
                wrote_mirror = True
            elif (payload := build(conn.driver)) is not None:
                wrote_mirror |= await self._mirror_write_payloads(conn, [payload])
        # A driver with no payload for this effect wrote nothing, so the
        # command did not happen — however willing the plan was.
        if plan["sync_primary"] and wrote_primary:
            self._current_effect_code = code
        return None if wrote_primary or wrote_mirror else NO_TARGET

    async def _set_brightness(self, value: int) -> None:
        driver = self._require_driver()
        payloads = driver.brightness_payloads(value)
        if payloads:
            await self._write_many(
                payloads,
                localization_manager.status_ble_event("brightness_set", value=value),
            )
            # Mirror brightness, falling back to colour for drivers without it.
            await self._fan_out(
                lambda d: d.brightness_payloads(value)
                or d.color_payloads(self._last_red, self._last_green, self._last_blue)
            )
            return
        if self._white_on_its_own(driver):
            # Dimming a strip that shows its white must not put the colour back.
            await self._write_white_back(driver, localization_manager.status_ble_event("brightness_set", value=value))
            return
        await self._write_many(
            driver.color_payloads(self._last_red, self._last_green, self._last_blue),
            localization_manager.status_ble_event(
                "color_set",
                red=self._last_red,
                green=self._last_green,
                blue=self._last_blue,
            ),
        )
        await self._fan_out(lambda d: d.color_payloads(self._last_red, self._last_green, self._last_blue))

    async def _set_static_color(self, red: int, green: int, blue: int, brightness: int) -> None:
        self._current_effect_code = 0
        self._colour_ends_white()
        try:
            await self._set_brightness(brightness)
            await asyncio.sleep(0.05)
        except RuntimeError:
            # Some BLEDOM-compatible clones reject standalone brightness writes.
            # Applying RGB should still work, so do not block the color command.
            pass
        await self._set_color(red, green, blue)

    async def _fade_to(
        self,
        start: tuple[int, int, int],
        end: tuple[int, int, int],
        start_brightness: int,
        end_brightness: int,
        seq: int,
    ) -> None:
        """Stream a short interpolation of colour (and brightness, when it also
        changes) from start to end, then lock in the final scene. Aborts early if
        a newer command bumped ``_fade_seq`` (latest target wins). The BLE write
        rate paces the fade; mirrors follow the per-frame colour writes.
        """
        self._current_effect_code = 0
        self._colour_ends_white()
        fade_brightness = start_brightness != end_brightness
        if not fade_brightness:
            # Brightness isn't changing — set it once, then fade only the colour.
            try:
                await self._set_brightness(end_brightness)
                await asyncio.sleep(0.04)
            except RuntimeError:
                pass
        frames = fade_frames(start, end, FADE_STEPS)
        total = len(frames)
        for index, frame in enumerate(frames[:-1], start=1):
            if seq != self._fade_seq:
                return  # a newer colour/brightness command superseded this fade
            try:
                if fade_brightness and self._driver is not None:
                    value = round(start_brightness + (end_brightness - start_brightness) * (index / total))
                    payloads = self._driver.brightness_payloads(value)
                    if payloads:
                        await self._write_many(payloads, "", quiet=True, stream=True)
                await self._set_color_stream(*frame)
            except BLE_OPERATION_ERRORS:
                break
        if seq != self._fade_seq:
            return
        if fade_brightness:
            try:
                await self._set_brightness(end_brightness)
                await asyncio.sleep(0.03)
            except RuntimeError:
                pass
        await self._set_color(*end)

    @staticmethod
    def _effect_sequence(driver: LedBleDriver, code: int) -> EffectSequence | None:
        build = getattr(driver, "effect_sequence", None)
        return build(code) if build is not None else None

    @staticmethod
    def _effect_animation(driver: LedBleDriver, code: int):
        build = getattr(driver, "effect_animation", None)
        return build(code) if build is not None else None

    async def _write_effect_sequence(
        self, sequence: EffectSequence, code: int, *, conn: DeviceConnection | None = None,
    ) -> None:
        """Upload through the existing command lock, with no fragment retries."""
        if isinstance(conn, DeviceConnection) and not await conn.frames.quiesce(WRITE_TIMEOUT_SECONDS):
            raise RuntimeError(localization_manager.t("error.mirror_write_busy"))
        client = self._client if conn is None else conn.client
        characteristic = self._write_characteristic if conn is None else conn.write_characteristic
        if client is None or characteristic is None:
            raise ConnectionLostError("Connect to the LED strip first.")

        def check_connection() -> None:
            current = client is self._client if conn is None else any(item is conn for item in self._mirror_connections)
            if not current or not self._connection_is_open(client):
                if conn is None and current:
                    self._start_reconnect_after_connection_loss()
                raise ConnectionLostError("BLE connection changed during the effect upload.")

        for index, frame in enumerate(sequence.frames, 1):
            check_connection()
            error = await self._write_attempt(characteristic, frame, False, client=client)
            if error is not None:
                address = self._primary_address() if conn is None else conn.address
                self._record_ble_history("effect_upload_failed", address=address, code=code, frame=index, error=str(error))
                raise error
            await asyncio.sleep(sequence.interval_seconds)
        check_connection()
        if conn is None:
            self._zone_output = None
        self.status_changed.emit(localization_manager.status_ble_event("effect_sent", code=f"{code:02X}"))

    async def _set_effect(self, code: int) -> None:
        # Whatever effect comes next, an animation the app was playing ends.
        self._effect_animation_seq = getattr(self, "_effect_animation_seq", 0) + 1
        if code == 0:
            if self.active_effect_uses_sequence():
                await self._set_color(self._last_red, self._last_green, self._last_blue)
            self._current_effect_code = 0
            self.status_changed.emit(localization_manager.status_ble_event("static_color_mode"))
            return
        driver = self._require_driver()
        animation = self._effect_animation(driver, code)
        if animation is not None:
            self._start_effect_animation(animation, code)
            return
        sequence = self._effect_sequence(driver, code)
        if sequence is not None:
            await self._write_effect_sequence(sequence, code)
            self._current_effect_code = int(code)
            for conn in self._command_mirrors():
                mirror_sequence = self._effect_sequence(conn.driver, code)
                if mirror_sequence is not None:
                    try:
                        await self._write_effect_sequence(mirror_sequence, code, conn=conn)
                    except BLE_OPERATION_ERRORS:
                        continue
            return
        payload = driver.effect_payload(code)
        if payload is None:
            raise RuntimeError("Built-in effects are not supported by this controller yet.")
        await self._write(payload, localization_manager.status_ble_event("effect_applied", code=f"{code:02X}"))
        self._note_white_after_color(driver)
        # Mirror the same effect code (best-effort; identical controllers match).
        await self._fan_out(lambda d: d.effect_payload(code))
        # Some BLEDOM clones ignore the first effect command when switching from
        # another running effect (e.g. fade → rainbow). A quiet re-send makes the
        # switch reliable without spamming the log.
        await asyncio.sleep(0.08)
        try:
            await self._write(payload, "", quiet=True)
        except BLE_OPERATION_ERRORS:
            pass
        self._current_effect_code = int(code)

    async def _set_effect_with_speed(self, code: int, speed: int) -> None:
        driver = self._require_driver()
        if code == 0 or self.effect_uses_sequence(code):
            await self._set_effect(code)
            return
        combined_builder = getattr(driver, "effect_payload_with_speed", None)
        combined_payload = combined_builder(code, speed) if combined_builder is not None else driver.effect_payload(code)
        default_payload = driver.effect_payload(code)
        if combined_payload is not None and combined_payload != default_payload:
            await self._write(combined_payload, localization_manager.status_ble_event("effect_applied", code=f"{code:02X}"))
            self._current_effect_code = int(code)
            self._note_white_after_color(driver)
            return
        await self._set_effect(code)
        await asyncio.sleep(0.04)
        payload = driver.speed_payload(speed)
        if payload is not None:
            await self._write(payload, localization_manager.status_ble_event("effect_speed_set", value=speed))

    def _start_effect_animation(self, animation, code: int) -> None:
        """Play ``animation`` on the main strip and every strip with it.

        It runs until anything else is asked of the strip: a colour, another
        effect, a stream, power. Brightness is left to change on top of it.
        """
        self._current_effect_code = int(code)
        self._zone_output = None
        seq = self._effect_animation_seq
        fade_seq = getattr(self, "_fade_seq", 0)
        self._effect_animation_task = asyncio.get_running_loop().create_task(
            self._play_effect_animation(animation, seq, fade_seq)
        )
        self.status_changed.emit(localization_manager.status_ble_event("effect_sent", code=f"{code:02X}"))

    def _effect_animation_current(self, seq: int, fade_seq: int) -> bool:
        return (
            not self._shutdown_started
            and getattr(self, "_effect_animation_seq", 0) == seq
            and getattr(self, "_fade_seq", 0) == fade_seq
        )

    async def _play_effect_animation(self, animation, seq: int, fade_seq: int) -> None:
        started = time.monotonic()
        while self._effect_animation_current(seq, fade_seq):
            red, green, blue = animation.color_at(time.monotonic() - started)
            async with self._operation_lock:
                # Rechecked under the lock: the command that held it may be
                # the one that ended this animation.
                if not self._effect_animation_current(seq, fade_seq):
                    return
                if self._connection_is_open(self._client):
                    try:
                        await self._write_many(self._require_driver().color_payloads(red, green, blue), "",
                                               quiet=True, stream=True)
                        await self._fan_out(lambda d, rgb=(red, green, blue): d.color_payloads(*rgb), stream=True)
                    except BLE_OPERATION_ERRORS + DRIVER_CAPABILITY_ERRORS:
                        # A lost link is the reconnect's business; it puts the
                        # effect back, which starts a fresh animation.
                        pass
                    self._last_red, self._last_green, self._last_blue = red, green, blue
            await asyncio.sleep(animation.interval_seconds)

    async def _set_effect_speed(self, value: int) -> None:
        driver = self._require_driver()
        current_effect_code = getattr(self, "_current_effect_code", 0)
        if current_effect_code:
            combined_builder = getattr(driver, "effect_payload_with_speed", None)
            combined_payload = combined_builder(current_effect_code, value) if combined_builder is not None else driver.effect_payload(current_effect_code)
            default_payload = driver.effect_payload(current_effect_code)
            if combined_payload is not None and combined_payload != default_payload:
                await self._write(combined_payload, localization_manager.status_ble_event("effect_speed_set", value=value))
                return
        payload = driver.speed_payload(value)
        if payload is None:
            raise RuntimeError("Built-in effects are not supported by this controller yet.")
        await self._write(payload, localization_manager.status_ble_event("effect_speed_set", value=value))

    async def _establish_connection(
        self,
        address: str,
        preferred_driver_id: str | None,
        *,
        force_driver_id: str | None = None,
        offer_candidates: bool = False,
    ) -> DeviceConnection:
        """Find, connect to and identify a controller, returning a ready
        DeviceConnection. Shared by the primary connect path and (later)
        additional mirror devices. Owns the client until setup succeeds.

        ``force_driver_id`` bypasses auto-detection and drives the device with a
        specific driver (used when the user accepts a "try as X" suggestion).
        When ``offer_candidates`` is set and nothing matches, the best safe guess
        is emitted via ``protocol_candidate_found`` before the unsupported error.
        """
        scanned = find_device(self._last_scan_results, address)
        mini_rgb = scanned is not None and scanned.get("driver_id") == ZenggeMiniRGBDriver.id
        if scanned is not None and scanned.get("known_id") and not scanned.get("supported"):
            raise ProtocolCompatibilityError(localization_manager.t("error.controller_unsupported"))
        device = await asyncio.wait_for(
            BleakScanner.find_device_by_address(address, timeout=FIND_DEVICE_TIMEOUT_SECONDS),
            timeout=FIND_DEVICE_TIMEOUT_SECONDS + 2.0,
        )
        if device is None:
            raise RuntimeError("Device not found. Make sure it is powered on and nearby.")
        if is_recognised_only_name(str(device.name or "")) and not mini_rgb:
            raise ProtocolCompatibilityError(localization_manager.t("error.controller_unsupported"))

        client = BleakClient(device, disconnected_callback=self._handle_unexpected_disconnect)
        try:
            await asyncio.wait_for(client.connect(), timeout=CONNECT_TIMEOUT_SECONDS)
            return self._prepare_connection(
                address, client, device, preferred_driver_id, scanned=scanned, mini_rgb=mini_rgb,
                force_driver_id=force_driver_id, offer_candidates=offer_candidates,
            )
        except (Exception, asyncio.CancelledError):
            try:
                await asyncio.wait_for(client.disconnect(), timeout=CONNECT_TIMEOUT_SECONDS)
            except Exception:
                pass
            raise

    def _prepare_connection(
        self, address: str, client: BleakClient, device: BLEDevice, preferred_driver_id: str | None,
        *, scanned: dict | None, mini_rgb: bool, force_driver_id: str | None, offer_candidates: bool,
    ) -> DeviceConnection:
        services = client.services
        name = (device.name or "").strip()
        if not name and preferred_driver_id:
            # The address lookup may finish before the scan response with the model name.
            if scanned is not None and scanned.get("supported"):
                name = scanned["name"]
        if mini_rgb:
            candidate = get_driver_by_id(ZenggeMiniRGBDriver.id)
            driver = candidate if candidate is not None and candidate.pick_write_characteristic(services) else None
        else:
            driver = detect_connected_driver(name, services, preferred_id=preferred_driver_id)
        if driver is None and force_driver_id and not mini_rgb:
            # The user chose to try a specific driver on this unrecognised device.
            forced = get_driver_by_id(force_driver_id)
            if forced is not None and forced.allow_protocol_guess and forced.pick_write_characteristic(services) is not None:
                driver = forced
        if driver is None:
            # Keep the full technical detail (services + characteristics) in the
            # diagnostics history for driver work, but show the user a friendly,
            # actionable line instead of the raw GATT dump.
            diagnostic = self._protocol_detection_diagnostic(device, services, preferred_driver_id)
            self._record_ble_history("protocol_mismatch", details=diagnostic)
            if offer_candidates and not force_driver_id and not mini_rgb:
                candidates = probe_driver_candidates(name, services)
                if candidates:
                    best = candidates[0]
                    self.protocol_candidate_found.emit(address, best.driver_id, best.display_name)
            raise ProtocolCompatibilityError(localization_manager.t("error.controller_unsupported"))
        # Its own driver for this link: a second strip of the same kind in the
        # group must not reset, or reconfigure, the one already connected.
        fresh = getattr(driver, "fresh", None)
        if callable(fresh):
            driver = fresh()
        driver.reset_runtime_state()
        if hasattr(driver, "configure_for_device"):
            driver.configure_for_device(name)
        driver.remember_brightness(self._last_brightness)
        characteristic = driver.pick_write_characteristic(services)
        if characteristic is None:
            raise RuntimeError("No writable GATT characteristic was found on this device.")
        return DeviceConnection(
            address=address,
            client=client,
            device=device,
            driver=driver,
            write_characteristic=characteristic,
            write_characteristics=driver.collect_write_characteristics(services),
        )

    # --- Mirror (multi-device) -------------------------------------------
    def _queue_mirror(self, address: str, *, quiet: bool) -> None:
        if self._shutdown_started or not self._loop.is_running():
            return
        work = self._add_mirror(address, self._client, quiet=quiet)
        try:
            future = asyncio.run_coroutine_threadsafe(work, self._loop)
        except RuntimeError:
            work.close()
            return
        future.add_done_callback(self._handle_future)

    async def _add_mirror(self, address: str, primary, *, quiet: bool = False) -> None:
        if primary is None:
            if not quiet:
                self.error_occurred.emit(localization_manager.t("error.mirror_no_primary"))
            return
        try:
            await self._mirror_joins.join(self, address, primary)
        except Exception:
            if not quiet:
                raise
            if primary is self._client and not self._shutdown_started:
                self.status_changed.emit(localization_manager.status_ble_event("mirror_unavailable", address=address))

    async def _mirror_joined(self, conn: DeviceConnection) -> None:
        address = conn.address
        self._note_link_activity(conn.client)
        self._ensure_keepalive()
        await self._repaint_zones_for_group()
        if not any(item is conn for item in self._mirror_connections):
            return
        self.status_changed.emit(
            localization_manager.status_ble_event(
                "mirror_added",
                name=(conn.device.name or "").strip() or address,
                address=address,
            )
        )
        self.mirrors_changed.emit(self.mirror_addresses())
        await self._sync_mirror(conn)

    async def _repaint_zones_for_group(self) -> None:
        """A group shows one colour. Halves left on the main strip would not match
        the strip that just joined it, which is given the app's current colour."""
        saved = getattr(self, "_zone_output", None)
        if saved is None:
            return
        self._zone_output = None
        if saved[0] != self._primary_address() or self._driver is None:
            return
        try:
            await self._write_many(
                self._driver.color_payloads(self._last_red, self._last_green, self._last_blue), "", quiet=True
            )
        except BLE_OPERATION_ERRORS:
            # The group is already formed; the next colour command repaints it.
            pass

    async def _remove_mirror(self, address: str) -> None:
        # A join submitted in the same event-loop turn may only have
        # registered after the early cancellation in remove_mirror_device.
        self._mirror_joins.cancel(address)
        key = normalize_address(address)
        conn = next((c for c in self._mirror_connections if normalize_address(c.address) == key), None)
        if conn is None:
            return
        self._mirror_connections.remove(conn)
        if isinstance(conn, DeviceConnection):
            conn.frames.retire()
        try:
            await conn.client.disconnect()
        except BLE_OPERATION_ERRORS:
            pass
        self.status_changed.emit(localization_manager.status_ble_event("mirror_removed", address=address))
        self.mirrors_changed.emit(self.mirror_addresses())

    async def _promote_mirror(self, address: str, *, keep_old_as_extra: bool = True) -> None:
        if self._client is None or self._device is None or self._driver is None:
            return
        # Park the live primary as a connection object so the swap is a plain
        # exchange of roles — no disconnect, no re-pairing, no flicker.
        current = DeviceConnection(
            address=self._primary_address(),
            client=self._client,
            device=self._device,
            driver=self._driver,
            write_characteristic=self._write_characteristic,
            write_characteristics=list(self._write_characteristics),
            preferred_payload_indices=dict(self._preferred_payload_indices),
            pacer=self._pacer,
            state_listening=getattr(self, "_state_listening", False),
        )
        swapped = swap_primary(current, list(self._mirror_connections), address)
        if swapped is None:
            return
        promoted, _ = swapped
        if not await promoted.frames.quiesce(WRITE_TIMEOUT_SECONDS):
            raise RuntimeError(localization_manager.t("error.mirror_write_busy"))
        # A disconnect callback can remove any link while the last frame drains.
        if self._client is not current.client or not self._connection_is_open(current.client):
            return
        swapped = swap_primary(current, self._mirror_connections, address)
        if swapped is None or swapped[0] is not promoted or not self._connection_is_open(promoted.client):
            return
        _, mirrors = swapped
        promoted.frames.retire()

        # "Switch" rather than "swap": drop the old primary from the mirror set
        # in the same operation, before any further light command can fan out.
        dropped = None
        if not keep_old_as_extra:
            mirrors = [conn for conn in mirrors if conn is not current]
            dropped = current

        self._mirror_joins.cancel_all()
        self._mirror_connections = list(mirrors)
        self._client = promoted.client
        self._state_listening = promoted.state_listening
        self._poll_generation = -1
        self._device = promoted.device
        self._driver = promoted.driver
        if getattr(current.driver, "id", None) != getattr(promoted.driver, "id", None):
            self._current_effect_code = 0
        self._write_characteristic = promoted.write_characteristic
        self._write_characteristics = list(promoted.write_characteristics)
        self._preferred_payload_indices = dict(promoted.preferred_payload_indices)
        self._pacer = promoted.pacer
        # Reconnect must now chase the new main strip, not the old one.
        self._reconnect_address = promoted.address

        # Tear the dropped link down only after the roles are already in place,
        # so nothing can be written to it in between.
        if dropped is not None:
            try:
                await dropped.client.disconnect()
            except Exception:
                pass

        if self._client is not promoted.client:
            return
        name = (promoted.device.name or "").strip() if promoted.device is not None else ""
        self.mirrors_changed.emit(self.mirror_addresses())
        self.primary_changed.emit(promoted.address, name)
        # Spell out what happened to the strip that used to be the main one —
        # "X is now primary" alone left users wondering why the other one still
        # lit up (it keeps mirroring) or went dark (it was dropped).
        old_name = (current.device.name or "").strip() if current.device is not None else ""
        self.status_changed.emit(
            localization_manager.status_ble_event(
                "primary_changed_kept" if keep_old_as_extra else "primary_changed_dropped",
                name=name or promoted.address,
                address=promoted.address,
                old_name=old_name or current.address,
            )
        )
        if await self._listen_for_state(promoted.client):
            state = await self._query_device_state()
            if state is not None and self._client is promoted.client:
                self._adopt_device_state(state)

    async def _disconnect_all_mirrors(self) -> None:
        mirrors = getattr(self, "_mirror_connections", None) or []
        self._mirror_connections = []
        for conn in mirrors:
            if isinstance(conn, DeviceConnection):
                conn.frames.retire()
        for conn in mirrors:
            try:
                await conn.client.disconnect()
            except BLE_OPERATION_ERRORS:
                pass
        if mirrors:
            self.mirrors_changed.emit([])

    async def _sync_mirror(self, conn: DeviceConnection) -> None:
        """Bring a freshly added mirror in line with the current strip state."""
        try:
            if not self._desired_power_on:
                await self._mirror_write_payloads(conn, conn.driver.power_payloads(False))
                return
            await self._mirror_write_payloads(conn, conn.driver.power_payloads(True))
            await asyncio.sleep(0.1)
            await self._mirror_write_payloads(conn, conn.driver.brightness_payloads(self._last_brightness))
            await asyncio.sleep(0.06)
            if self._current_effect_code:
                code = self._current_effect_code
                sequence = self._effect_sequence(conn.driver, code)
                if sequence is not None:
                    await self._write_effect_sequence(sequence, code, conn=conn)
                    return
                payload = conn.driver.effect_payload(code)
                if payload is not None:
                    await self._mirror_write_payloads(conn, [payload])
                    return
            await self._mirror_write_payloads(
                conn, conn.driver.color_payloads(self._last_red, self._last_green, self._last_blue)
            )
        except BLE_OPERATION_ERRORS + DRIVER_CAPABILITY_ERRORS:
            pass

    def _command_mirrors(self) -> tuple[DeviceConnection, ...]:
        # A primary reconnect restores only that link. In particular, do not
        # overwrite power or colour applied to an extra by an addressed scene.
        if getattr(self, "_restoring_primary", False):
            return ()
        return tuple(getattr(self, "_mirror_connections", ()))

    async def _fan_out(self, build, *, stream: bool = False) -> None:
        """Run ``build(driver)`` for each mirror and write the result. No-op (and
        zero cost) when there are no mirrors, so the single-device path is
        unaffected. ``build`` returns a payload, a list of variants, or None.
        """
        for conn in self._command_mirrors():
            try:
                result = build(conn.driver)
            except DRIVER_CAPABILITY_ERRORS:
                continue
            if result is None:
                continue
            if isinstance(result, (bytes, bytearray)):
                payloads = [bytes(result)]
            elif isinstance(result, (list, tuple)):
                payloads = [payload for payload in result if payload is not None]
            else:
                continue
            try:
                await self._mirror_write_payloads(conn, payloads, stream=stream)
            except BLE_OPERATION_ERRORS:
                continue

    async def _mirror_write_payloads(self, conn: DeviceConnection, payloads, *, stream: bool = False) -> bool:
        """Best-effort write of one payload variant to a mirror; failures swallowed.

        Returns True only when a write actually succeeded. Fire-and-forget
        callers ignore it, but a tracked command must not report success for a
        mirror that had nothing to send, no writable characteristic, or refused
        every attempt — the executor above trusts this verdict and cannot see
        past it.

        Paced on that mirror's own link unless this is a streaming/fade frame."""
        if not payloads:
            return False
        if isinstance(conn, DeviceConnection) and not await conn.frames.quiesce(WRITE_TIMEOUT_SECONDS):
            return False
        if not stream:
            wait = conn.pacer.reserve()
            if wait > 0:
                await asyncio.sleep(wait)
        for index, payload in enumerate(payloads):
            for characteristic in self._connection_candidates(conn):
                properties = {prop.lower() for prop in characteristic.properties}
                prefer_response = "write" in properties and "write-without-response" not in properties
                for response in (prefer_response, not prefer_response):
                    if await self._write_attempt(characteristic, payload, response, client=conn.client) is None:
                        if isinstance(conn, DeviceConnection):
                            conn.stream_route = (characteristic, response)
                            key = (conn.driver.id, tuple(self._payload_signature(item) for item in payloads))
                            conn.preferred_payload_indices[key] = index
                        return True
        return False

    @staticmethod
    def _connection_candidates(conn: DeviceConnection) -> list:
        raw = conn.write_characteristics or ([conn.write_characteristic] if conn.write_characteristic is not None else [])
        ordered: list = []
        seen: set[str] = set()
        for characteristic in raw:
            if characteristic is None:
                continue
            properties = {prop.lower() for prop in characteristic.properties}
            if not {"write", "write-without-response"} & properties:
                continue
            uuid = str(characteristic.uuid)
            if uuid in seen:
                continue
            ordered.append(characteristic)
            seen.add(uuid)
        return ordered

    async def _connect(self, address: str, *, from_reconnect: bool = False, force_driver_id: str | None = None) -> None:
        await self._disconnect(cancel_reconnect=not from_reconnect)
        preferred_driver_id = self._scan_driver_hints.get(address)
        connection = await self._establish_connection(
            address, preferred_driver_id, force_driver_id=force_driver_id, offer_candidates=True
        )
        if self._shutdown_started or self._manual_disconnect_requested:
            await connection.client.disconnect()
            raise asyncio.CancelledError
        if not self._connection_is_open(connection.client):
            try:
                await asyncio.wait_for(connection.client.disconnect(), CONNECT_TIMEOUT_SECONDS)
            except BLE_OPERATION_ERRORS:
                pass
            raise ConnectionLostError("BLE connection was lost during setup.")

        self._client = connection.client
        self._state_listening = False
        self._device = connection.device
        self._driver = connection.driver
        self._write_characteristic = connection.write_characteristic
        self._write_characteristics = connection.write_characteristics
        self._reconnect_address = address
        self._manual_disconnect_requested = False
        self._clear_last_ble_error()
        # Fresh link: start timing this session and forget the old write pacing.
        self._session_started_at = time.monotonic()
        self._pacer.reset()
        self._note_link_activity(connection.client)
        self._ensure_keepalive()
        self.connected_changed.emit(True, address)
        self.status_changed.emit(
            localization_manager.status_ble_event(
                "driver_selected",
                driver=connection.driver.display_name,
            )
        )
        if getattr(connection.driver, "experimental", False):
            self.status_changed.emit(localization_manager.status_ble_event("experimental_driver"))
        self.status_changed.emit(
            localization_manager.status_ble_event(
                "connected_via",
                name=(connection.device.name or "").strip() or address,
                uuid=str(connection.write_characteristic.uuid),
            )
        )
        if self._write_characteristics:
            uuids = ", ".join(str(item.uuid) for item in self._write_characteristics)
            self.status_changed.emit(localization_manager.status_ble_event("candidate_characteristics", uuids=uuids))
        await self._greet(connection, from_reconnect=from_reconnect)
        # Still under the command lock, so nothing the user asks for meanwhile
        # can go out between the questions and be taken for the answer. After a
        # reconnect the app puts its own state back instead of taking the strip's,
        # but still asks: the answer also says what the strip has (a white LED).
        if await self._listen_for_state(connection.client):
            state = await self._query_device_state()
            if state is not None and not from_reconnect:
                self._adopt_device_state(state)
        self.white_channel_changed.emit(self.has_white_channel())
        # A controller that has just answered may now be asked while idle too.
        self._ensure_keepalive()

    async def _disconnect(self, *, cancel_reconnect: bool = True) -> None:
        # An animation belongs to the strip it was started on: the next strip
        # connected, maybe of another kind, must not inherit it.
        self._effect_animation_seq = getattr(self, "_effect_animation_seq", 0) + 1
        if cancel_reconnect:
            self._cancel_reconnect()
        # Retire it before yielding: a disconnect callback during a switch
        # must not start reconnecting to the previous device.
        client = self._client
        if client is not None:
            self._clear_connection_state()
        self._mirror_joins.cancel_all()
        if cancel_reconnect:
            await self._disconnect_all_mirrors()
        if client is not None:
            try:
                await client.disconnect()
            finally:
                self._close_session(manual=True)
                self.connected_changed.emit(False, "")
                self.status_changed.emit(localization_manager.status_ble_event("disconnected"))

    async def _greet(self, connection, *, from_reconnect: bool) -> None:
        """Send what the controller needs to hear before it takes commands."""
        greeting = connection.driver.greeting()
        if greeting is None:
            return
        for frame in greeting.frames:
            if await self._write_to_characteristic(connection.write_characteristic, frame) is not None:
                return
            await asyncio.sleep(greeting.interval_seconds)
        if connection.driver.greeting_switches_off and not from_reconnect:
            # Say so rather than show a strip as lit that the greeting put out.
            self._adopt_device_state(DeviceState(power=False))

    # -- Reading the state back --------------------------------------------

    async def _listen_for_state(self, client) -> bool:
        """Subscribe to the characteristic the primary strip answers on."""
        driver = self._driver
        uuids = getattr(driver, "state_notify_uuids", ())
        if client is not self._client or not uuids:
            return False
        if getattr(self, "_state_listening", False):
            return True
        wanted = {uuid.lower() for uuid in uuids}
        for service in getattr(client, "services", None) or ():
            for characteristic in service.characteristics:
                if str(characteristic.uuid).lower() not in wanted:
                    continue
                if not {"notify", "indicate"} & {prop.lower() for prop in characteristic.properties}:
                    continue
                try:
                    await asyncio.wait_for(
                        client.start_notify(
                            characteristic, lambda _sender, data, link=client: self._on_state_frame(link, data)
                        ),
                        timeout=WRITE_TIMEOUT_SECONDS,
                    )
                except BLE_OPERATION_ERRORS as exc:
                    self._record_ble_history("state_listen_failed", error=self._exception_message(exc))
                    return False
                if client is not self._client:
                    return False
                self._state_listening = True
                return True
        return False

    def _on_state_frame(self, client, data) -> None:
        driver = self._driver
        if client is not self._client or driver is None:
            return
        reading = self._state_reading
        if reading is not None:
            state = driver.read_state(bytes(data), reading.state)
            if state is not None:
                reading.state = state
                if driver.state_complete(state):
                    reading.done.set()
            return
        # Unasked for: the answer to the question an idle link is kept with.
        state = driver.read_state(bytes(data), DeviceState())
        if state is None or self._poll_generation != self._command_generation:
            return
        if self._state_differs(state) and not self._state_refresh_pending and not self._shutdown_started:
            self._state_refresh_pending = True
            self._submit(self._refresh_device_state())

    async def _refresh_device_state(self) -> None:
        try:
            state = await self._query_device_state()
            if state is not None:
                self._adopt_device_state(state)
        finally:
            self._state_refresh_pending = False

    async def _query_device_state(self) -> DeviceState | None:
        """Ask the primary strip what it shows. Runs as a command, under the
        command lock, so no other command can be written in between."""
        driver, client, characteristic = self._driver, self._client, self._write_characteristic
        if driver is None or client is None or characteristic is None:
            return None
        questions = driver.state_query_payloads()
        if not questions:
            return None
        reading = _StateReading()
        self._state_reading = reading
        generation = self._command_generation
        try:
            for question in questions:
                if await self._write_to_characteristic(characteristic, question) is not None:
                    return None
                await asyncio.sleep(STATE_QUERY_GAP_SECONDS)
            try:
                await asyncio.wait_for(reading.done.wait(), STATE_READ_TIMEOUT_SECONDS)
            except TimeoutError:
                pass  # what did arrive is still true
        finally:
            self._state_reading = None
        if client is not self._client or self._command_generation != generation:
            return None
        return None if reading.state == DeviceState() else reading.state

    def _playing_itself(self) -> bool:
        """An effect the app plays colour by colour: the strip calls it a colour."""
        return self._effect_animation(self._driver, self._current_effect_code) is not None

    def _state_differs(self, state: DeviceState) -> bool:
        if state.power is not None and state.power != self._desired_power_on:
            return True
        if state.brightness is not None and state.brightness != self._last_brightness:
            return True
        if state.effect_code is not None and state.effect_code != self._current_effect_code:
            return not (state.effect_code == 0 and self._playing_itself())
        if state.white is not None and self._driver.has_white_channel():
            sent = round(getattr(self, "_last_white", 0) * 255 / 100 * self._last_brightness / 100)
            if abs(int(state.white) - sent) > STATE_COLOR_TOLERANCE:
                return True
        if state.rgb is not None and state.effect_code == 0:
            sent = self._driver.shown_color((self._last_red, self._last_green, self._last_blue))
            return not self._same_color(state.rgb, sent)
        return False

    @staticmethod
    def _same_color(first, second) -> bool:
        return all(abs(int(a) - int(b)) <= STATE_COLOR_TOLERANCE for a, b in zip(first, second, strict=True))

    def _adopt_device_state(self, state: DeviceState) -> None:
        """Make what the strip said the app's own idea of it, and tell the window."""
        driver = self._driver
        if driver is None:
            return
        # A colour means something only while the strip shows colour.
        rgb = state.rgb if state.effect_code == 0 else None
        brightness = state.brightness
        if rgb is not None and brightness is None:
            # Read back already dimmed: the app's colour if that is what it sent,
            # otherwise a colour the strip got elsewhere, at full brightness.
            sent = (self._last_red, self._last_green, self._last_blue)
            if self._same_color(rgb, driver.shown_color(sent)):
                rgb = sent
            else:
                brightness = 100
        if state.power is not None:
            self._desired_power_on = state.power
        if brightness is not None:
            brightness = max(driver.minimum_brightness_percent, min(100, int(brightness)))
            self._last_brightness = brightness
            driver.remember_brightness(brightness)
        if rgb is not None:
            self._last_red, self._last_green, self._last_blue = (int(channel) for channel in rgb)
        white = None
        if state.white is not None and driver.has_white_channel():
            # Read back already dimmed, like the colour.
            scale = (brightness or self._last_brightness or 100) / 100
            white = max(0, min(100, round(int(state.white) * 100 / 255 / scale))) if scale else 0
            self._last_white = white
        effect = state.effect_code
        if effect == 0 and self._playing_itself():
            effect = None  # still the app's own effect, not a plain colour
        elif effect is not None and effect != 0 and not self.supports_effect_code(effect):
            effect = None
        if effect is not None:
            self._current_effect_code = effect
        understood = DeviceState(
            power=state.power,
            brightness=brightness,
            rgb=rgb,
            effect_code=effect,
            white=white,
            segment_colors=state.segment_colors,
        )
        self._record_ble_history("state_read", state=repr(understood))
        self.device_state_read.emit(understood)

    def _close_session(self, *, manual: bool) -> None:
        """Record how long the link lasted and why it ended. The duration feeds
        the adaptive reconnect backoff; the reason is shown to the user."""
        started = getattr(self, "_session_started_at", None)
        self._last_session_seconds = (time.monotonic() - started) if started is not None else None
        self._session_started_at = None
        self._last_disconnect_reason = classify_disconnect(
            manual=manual,
            error_text=getattr(self, "_last_ble_error", ""),
            session_seconds=self._last_session_seconds,
        )

    def last_disconnect_reason(self) -> str:
        """Stable reason code for the last dropped link ('' if never dropped)."""
        return getattr(self, "_last_disconnect_reason", "")

    def _clear_connection_state(self) -> None:
        reading = getattr(self, "_state_reading", None)
        if reading is not None:
            reading.done.set()
        self._poll_generation = -1
        self._state_listening = False
        self._client = None
        self._device = None
        self._driver = None
        self._write_characteristic = None
        self._write_characteristics = []
        self._preferred_payload_indices = {}

    def _request_cancel_reconnect(self) -> None:
        # The public entry points run on Qt's thread, not the task's loop.
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._cancel_reconnect)

    def _cancel_reconnect(self) -> None:
        task = self._reconnect_task
        if task is not None and not task.done():
            task.cancel()
        self._reconnect_task = None

    def _handle_unexpected_disconnect(self, client) -> None:
        if self._shutdown_started or self._manual_disconnect_requested:
            return
        if not self._loop.is_running():
            return
        self._loop.call_soon_threadsafe(self._on_unexpected_disconnect, client)

    def _on_unexpected_disconnect(self, client) -> None:
        if self._shutdown_started:
            return
        if client is self._client:
            if self._manual_disconnect_requested:
                return
            self._start_reconnect_after_connection_loss()
            return
        # A stale callback from a previously removed link is ignored.
        for conn in list(getattr(self, "_mirror_connections", None) or []):
            if conn.client is client:
                self._mirror_connections.remove(conn)
                if isinstance(conn, DeviceConnection):
                    conn.frames.retire()
                self.status_changed.emit(localization_manager.status_ble_event("mirror_lost", address=conn.address))
                self.mirrors_changed.emit(self.mirror_addresses())
                self.mirror_lost.emit(conn.address)
                return

    def _start_reconnect_after_connection_loss(self) -> None:
        if self._shutdown_started or self._manual_disconnect_requested:
            return
        device = self._device
        address = device.address if device is not None else self._reconnect_address
        name = (device.name or "").strip() if device is not None else ""
        if self._client is not None:
            self._close_session(manual=False)
            self._mirror_joins.cancel_all()
            self._clear_connection_state()
            self.connected_changed.emit(False, "")
            self._set_last_ble_error("BLE connection was lost. Reconnecting to the last controller...")
            self.status_changed.emit(
                localization_manager.status_ble_event("unexpected_disconnect", name=name or address, address=address)
            )
        if address and (self._reconnect_task is None or self._reconnect_task.done()):
            self._reconnect_address = address
            self._reconnect_task = self._loop.create_task(self._reconnect(address))

    def _reconnect_delay(self, attempt: int) -> float:
        # Adaptive: a link that keeps dropping seconds after it reconnects backs
        # off faster, and jitter keeps several strips from retrying in lockstep.
        return reconnect_delay(
            attempt,
            last_session_seconds=getattr(self, "_last_session_seconds", None),
            jitter=RECONNECT_JITTER,
        )

    async def _reconnect(self, address: str) -> None:
        for attempt in range(1, RECONNECT_ATTEMPTS + 1):
            if self._shutdown_started or self._manual_disconnect_requested:
                return
            delay = self._reconnect_delay(attempt)
            self.reconnect_scheduled.emit(address, attempt, RECONNECT_ATTEMPTS, float(delay))
            await asyncio.sleep(delay)
            if self._shutdown_started or self._manual_disconnect_requested:
                return
            self.status_changed.emit(
                localization_manager.status_ble_event(
                    "reconnect_attempt",
                    address=address,
                    attempt=attempt,
                    total=RECONNECT_ATTEMPTS,
                )
            )
            try:
                await self._run_serialized(self._reconnect_once(address))
            except BLE_OPERATION_ERRORS as exc:
                message = self._exception_message(exc)
                self._set_last_ble_exception(exc)
                self.status_changed.emit(
                    localization_manager.status_ble_event(
                        "reconnect_failed_attempt",
                        address=address,
                        attempt=attempt,
                        total=RECONNECT_ATTEMPTS,
                        error=message,
                    )
                )
                continue
            return
        self.status_changed.emit(localization_manager.status_ble_event("reconnect_give_up", address=address))
        self.reconnect_gave_up.emit(address)

    async def _reconnect_once(self, address: str) -> None:
        # Recheck after waiting for the command lock: the user may have stopped
        # reconnecting while a previous write was finishing.
        if self._shutdown_started or self._manual_disconnect_requested:
            return
        await self._connect(address, from_reconnect=True)
        client = self._client
        self._require_open_primary(client)
        self._restoring_primary = True
        try:
            await self._restore_state_after_reconnect()
        finally:
            self._restoring_primary = False
        # A second drop cannot spawn a new retry loop while this one is alive.
        # Let this attempt fail so the existing loop schedules the next one.
        self._require_open_primary(client)
        self.status_changed.emit(localization_manager.status_ble_event("reconnect_success", address=address))
        self.reconnect_succeeded.emit(address)

    async def _restore_state_after_reconnect(self) -> None:
        """After re-pairing, put the strip back the way the user left it.

        A power-cycled controller comes back in its own default state, so we
        re-apply the last power/brightness/colour (and effect, if one was
        running) to match what the app shows.
        """
        try:
            if not self._desired_power_on:
                await self._set_power(False)
                return
            await self._set_power(True, restore_state=True)
            if self._current_effect_code and not self.active_effect_uses_sequence():
                await asyncio.sleep(0.08)
                await self._set_effect(self._current_effect_code)
        except BLE_OPERATION_ERRORS as exc:
            self._set_last_ble_exception(exc)

    def _require_driver(self) -> LedBleDriver:
        if self._driver is None:
            raise RuntimeError("Connect to the LED strip first.")
        return self._driver

    def _require_open_primary(self, client) -> None:
        if client is None or client is not self._client:
            raise ConnectionLostError("BLE connection changed during an operation.")
        if not self._connection_is_open(client):
            self._start_reconnect_after_connection_loss()
            raise ConnectionLostError("BLE connection was lost. Reconnecting to the last controller...")

    async def _write(self, payload: bytes, description: str, *, quiet: bool = False, stream: bool = False) -> None:
        client = self._client
        if client is None or self._write_characteristic is None:
            raise RuntimeError("Connect to the LED strip first.")
        self._require_open_primary(client)

        # Pace discrete commands so cheap controllers don't get them back-to-back
        # (they silently drop or garble those). ``stream`` — not ``quiet`` — is the
        # exemption: streaming/fade frames already self-throttle by dropping
        # frames, and pacing them would cost smoothness. ``quiet`` only silences
        # the log, so quiet-but-discrete commands (scenes, addressed writes) are
        # still paced.
        if not stream:
            pacer = getattr(self, "_pacer", None)
            if pacer is None:
                pacer = WritePacer()
                self._pacer = pacer
            wait = pacer.reserve()
            if wait > 0:
                await asyncio.sleep(wait)
                self._require_open_primary(client)

        written_to: list[str] = []
        last_error: Exception | None = None

        for characteristic in self._ordered_write_candidates():
            if client is not self._client:
                raise ConnectionLostError("BLE connection changed during a write.")
            error = await self._write_to_characteristic(characteristic, payload)
            if isinstance(error, ConnectionLostError):
                raise error
            if error is None:
                written_to.append(str(characteristic.uuid))
            else:
                last_error = error

        if not written_to:
            if last_error is not None:
                self._set_last_ble_exception(last_error)
                if not quiet:
                    self.status_changed.emit(
                        localization_manager.status_ble_event("write_failed", error=self._exception_message(last_error))
                    )
            raise ProtocolCompatibilityError("Command could not be written to any compatible GATT characteristic.")

        if quiet:
            return
        self._record_ble_history(
            "command",
            description=description,
            payload=payload.hex(" "),
            targets=", ".join(written_to),
        )
        self.status_changed.emit(f"{description} ({payload.hex(' ')}) -> {', '.join(written_to)}")

    async def _write_to_characteristic(self, characteristic, payload: bytes) -> Exception | None:
        """Try writing payload to one characteristic with retry + response-mode fallback.
        Returns None on success, or the last exception on failure."""
        properties = {prop.lower() for prop in characteristic.properties}
        prefer_response = "write" in properties and "write-without-response" not in properties
        last_error: Exception | None = None
        client = self._client

        for attempt in range(WRITE_RETRY_ATTEMPTS + 1):
            if client is None or client is not self._client:
                return ConnectionLostError("BLE connection changed during a write.")
            error = await self._write_attempt(characteristic, payload, prefer_response, client=client)
            if client is not self._client:
                return ConnectionLostError("BLE connection changed during a write.")
            if error is None:
                return None
            # Retry with flipped response mode before giving up on this attempt
            error = await self._write_attempt(characteristic, payload, not prefer_response, client=client)
            if client is not self._client:
                return ConnectionLostError("BLE connection changed during a write.")
            if error is None:
                return None
            last_error = error
            if attempt < WRITE_RETRY_ATTEMPTS:
                self._emit_write_retry(characteristic, payload, attempt + 1, last_error)
                await asyncio.sleep(WRITE_RETRY_DELAY_SECONDS)

        return last_error

    async def _write_attempt(self, characteristic, payload: bytes, response: bool, *, client=None) -> Exception | None:
        """Single GATT write attempt. Returns None on success, exception on failure.

        ``client`` defaults to the primary connection; a mirror connection passes
        its own client so the same helper drives every controller.
        """
        target = client if client is not None else self._client
        if target is None:
            return ConnectionLostError("BLE connection was lost. Reconnecting to the last controller...")
        try:
            await asyncio.wait_for(
                target.write_gatt_char(characteristic, payload, response=response),
                timeout=WRITE_TIMEOUT_SECONDS,
            )
            self._note_link_activity(target)
            self._note_primary_write(target, payload)
            return None
        except BLE_OPERATION_ERRORS as exc:
            return exc

    def _note_primary_write(self, client, payload: bytes) -> None:
        driver = getattr(self, "_driver", None)
        if driver is None or client is not getattr(self, "_client", None):
            return
        if driver.is_state_query(payload):
            self._poll_generation = getattr(self, "_command_generation", 0)
        else:
            self._command_generation = getattr(self, "_command_generation", 0) + 1

    def _note_link_activity(self, client) -> None:
        activity = getattr(self, "_link_activity", None)
        if activity is not None:
            activity[id(client)] = time.monotonic()

    def _keepalive_links(self) -> list[tuple[object, object, bytes, float]]:
        """(client, characteristic, packet, interval) for every live link whose
        controller closes idle ones. The primary first, then each extra strip."""
        candidates = [(self._client, self._write_characteristic, self._driver)]
        candidates += [(conn.client, conn.write_characteristic, conn.driver) for conn in self._mirror_connections]
        links = []
        for client, characteristic, driver in candidates:
            if client is None or characteristic is None or driver is None:
                continue
            interval = driver.keepalive_interval_seconds
            payload = driver.keepalive_payload()
            if interval and payload:
                links.append((client, characteristic, payload, float(interval)))
        return links

    def _ensure_keepalive(self) -> None:
        if not self._keepalive_links():
            return
        task = getattr(self, "_keepalive_task", None)
        if task is None or task.done():
            # On the loop that made the connection, which is the BLE loop.
            self._keepalive_task = asyncio.get_running_loop().create_task(self._keep_links_alive())

    async def _keep_links_alive(self) -> None:
        """Give every idle link its controller's harmless packet before the
        controller gives up on it. A link that is already carrying commands or a
        stream needs nothing, so this only ever fills silence.

        The packet goes through the command lock: slipped between the fragments
        of a scene upload it would corrupt the upload. Ends by itself once no
        link needs it; whoever connects the next one starts it again.
        """
        while not self._shutdown_started:
            links = self._keepalive_links()
            if not links:
                self._link_activity.clear()
                return
            live = {id(link[0]) for link in links}
            for key in [key for key in self._link_activity if key not in live]:
                del self._link_activity[key]
            now = time.monotonic()
            for client, *_rest in links:
                self._link_activity.setdefault(id(client), now)
            wait = min(self._link_activity[id(client)] + interval - now for client, _c, _p, interval in links)
            if wait > 0:
                await asyncio.sleep(min(wait, 1.0))
                continue
            async with self._operation_lock:
                # Rechecked under the lock: whatever held it may have written,
                # dropped the link, or replaced it.
                for client, characteristic, payload, interval in self._keepalive_links():
                    idle = time.monotonic() - self._link_activity.get(id(client), 0.0)
                    if idle >= interval:
                        # A failure is left to the disconnect callback, which
                        # knows whether this link still matters; until then it
                        # is tried once per interval, not in a tight loop.
                        streaming = any(
                            isinstance(conn, DeviceConnection) and conn.client is client and conn.frames.busy()
                            for conn in self._mirror_connections
                        )
                        if not streaming and self._connection_is_open(client):
                            await self._write_attempt(characteristic, payload, False, client=client)
                        self._link_activity[id(client)] = time.monotonic()
            # Always give the loop a turn, whatever the writes above did.
            await asyncio.sleep(0)

    def _emit_write_retry(self, characteristic, payload: bytes, attempt: int, exc: Exception) -> None:
        self._record_ble_history(
            "retry",
            uuid=str(characteristic.uuid),
            attempt=attempt,
            total=WRITE_RETRY_ATTEMPTS,
            error=self._exception_message(exc),
            error_type=exc.__class__.__name__,
            payload=payload.hex(" "),
        )
        self.status_changed.emit(
            localization_manager.status_ble_event(
                "write_retry",
                uuid=str(characteristic.uuid),
                attempt=attempt,
                total=WRITE_RETRY_ATTEMPTS,
                error=self._exception_message(exc),
            )
        )

    def _protocol_detection_diagnostic(self, device: BLEDevice, services, preferred_driver_id: str | None = None) -> str:
        service_uuids = [str(service.uuid).lower() for service in services]
        characteristic_uuids = [
            str(characteristic.uuid).lower()
            for service in services
            for characteristic in service.characteristics
        ]
        return (
            "Device was found and matched a known controller family, but the command protocol differs. "
            f"Device: {(device.name or '').strip() or '-'} ({device.address or '-'}). "
            f"Expected driver: {preferred_driver_id or '-'}. "
            f"Services: {', '.join(service_uuids) or '-'}. "
            f"Characteristics: {', '.join(characteristic_uuids) or '-'}."
        )

    def _ordered_write_candidates(self) -> list[BleakGATTCharacteristic]:
        selected = self._write_characteristic
        raw_candidates = self._write_characteristics or ([selected] if selected is not None else [])
        ordered: list[BleakGATTCharacteristic] = []
        seen: set[str] = set()
        if selected is not None:
            raw_candidates = [selected, *raw_candidates]
        for characteristic in raw_candidates:
            if characteristic is None:
                continue
            properties = {prop.lower() for prop in characteristic.properties}
            if not {"write", "write-without-response"} & properties:
                continue
            uuid = str(characteristic.uuid)
            if uuid in seen:
                continue
            ordered.append(characteristic)
            seen.add(uuid)
        return ordered

    async def _write_many(
        self, payloads: list[bytes], description: str, *, quiet: bool = False, stream: bool = False
    ) -> None:
        if self._client is None or self._write_characteristic is None:
            raise RuntimeError("Connect to the LED strip first.")

        if not payloads:
            raise RuntimeError("Command could not be sent with any known protocol.")

        cache_key = (
            self._driver.id if self._driver is not None else "unknown",
            tuple(self._payload_signature(payload) for payload in payloads),
        )
        preferred_index = self._preferred_payload_indices.get(cache_key)
        ordered_payloads = list(enumerate(payloads))
        if preferred_index is not None and 0 <= preferred_index < len(payloads):
            ordered_payloads = [(preferred_index, payloads[preferred_index])] + [
                item for item in ordered_payloads if item[0] != preferred_index
            ]

        last_error: Exception | None = None
        for payload_index, payload in ordered_payloads:
            try:
                await self._write(payload, description, quiet=quiet, stream=stream)
                self._preferred_payload_indices[cache_key] = payload_index
                if self._driver is not None and hasattr(self._driver, "remember_working_payload"):
                    self._driver.remember_working_payload(payload)
                return
            except BLE_OPERATION_ERRORS as exc:
                if isinstance(exc, ConnectionLostError):
                    raise
                last_error = exc
                continue

        if last_error is not None:
            if isinstance(last_error, ConnectionLostError):
                raise last_error
            if isinstance(last_error, ProtocolCompatibilityError):
                diagnostic = self._protocol_mismatch_diagnostic(payloads)
                if not quiet:
                    self._set_last_ble_error(diagnostic)
                    self._record_ble_history("protocol_mismatch", details=diagnostic)
                    self.status_changed.emit(diagnostic)
                raise ProtocolCompatibilityError(diagnostic) from last_error
            raise RuntimeError("Command could not be sent with any known protocol.") from last_error
        raise RuntimeError("Command could not be sent with any known protocol.")

    def _protocol_mismatch_diagnostic(self, payloads: list[bytes]) -> str:
        snapshot = self.diagnostics_snapshot()
        device = snapshot.get("device", {})
        driver = snapshot.get("driver", {})
        write = snapshot.get("write", {})
        candidates = write.get("candidates", [])
        candidate_text = ", ".join(str(item.get("uuid", "")) for item in candidates) or "-"
        payload_text = " | ".join(payload.hex(" ") for payload in payloads) or "-"
        return (
            "Device was found and matched a known controller family, but the command protocol differs. "
            f"Device: {device.get('name') or '-'} ({device.get('address') or '-'}). "
            f"Driver: {driver.get('name') or driver.get('id') or '-'}. "
            f"Selected write characteristic: {write.get('selected_uuid') or '-'}. "
            f"Candidate write characteristics: {candidate_text}. "
            f"Tried payloads: {payload_text}."
        )

    @staticmethod
    def _payload_signature(payload: bytes) -> tuple[int, ...]:
        if len(payload) >= 9 and payload[0] == 0x7E:
            return (len(payload), payload[0], payload[2])
        if len(payload) == 7 and payload[0] == 0x56:
            return (len(payload), payload[0], payload[-2], payload[-1])
        if len(payload) == 3 and payload[0] == 0xCC:
            return (len(payload), payload[0], payload[2])
        if len(payload) >= 2:
            return (len(payload), payload[0], payload[1])
        return (len(payload), *payload)
