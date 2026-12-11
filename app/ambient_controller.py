from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from app.ambient_color import shape_color
from app.capture_regions import region_for_monitor
from app.color_stream import ColorStreamEngine
from app.live_sync_metrics import LiveSyncMetrics, LiveSyncReport
from app.screen_profiles import get_profile, resolve_configs
from app.screen_sample import RGB, extract_color, extract_zones, sample_step_for
from app.screen_temporal import TemporalFilter


@dataclass(frozen=True)
class AmbientOptions:
    """Immutable capture options. The UI thread swaps a whole new instance; the
    capture thread reads it each frame and re-resolves configs when it changes,
    so nothing mutates shared filter state across threads."""

    monitor_index: int = 0
    region: str = "full"  # full | center | bottom | top
    profile_id: str = "desktop"
    intensity: int = 55    # user boost on top of the profile (55 = neutral)
    smoothness: int = 65   # user smoothing on top of the profile (65 = neutral)
    interval_s: float = 0.05  # min gap between capture attempts; real dt is measured
    two_zones: bool = False


# A floor on the frame period (50 fps), and the pause used when a frame overran
# its slot — small enough to keep up, large enough to let other threads run.
_MIN_FRAME_PERIOD = 0.02
_CATCH_UP_YIELD = 0.002


@dataclass(frozen=True)
class ScreenSample:
    """One captured frame, described for whoever composes the final colour.

    Carries its own time and the run it belongs to for the same reason the music
    sample does: a queued signal is delivered later than it was emitted, so a
    receiver timing staleness from arrival would call a late frame fresh, and a
    frame emitted just before a stop can arrive after the next run has begun.
    """

    session_token: int = 0
    captured_at: float = 0.0
    rgb: tuple[int, int, int] = (0, 0, 0)
    frame_id: int = 0
    zones: tuple[RGB, RGB] | None = None
    raw_zones: tuple[RGB, RGB] | None = None
    raw_rgb: RGB | None = None


class _CaptureError(Exception):
    """The screen itself could not be read.

    Only ``mss`` construction and ``grab`` raise this. Everything after the pixels
    arrive is ours, and is reported as a processing error instead.
    """


def _region_for(monitor: dict, region: str) -> dict:
    # Shared with the picker that draws this rectangle, so the diagram cannot
    # describe a crop the loop does not take.
    return region_for_monitor(monitor, region)


class AmbientController(QObject):
    """Drives ambient screen-sync: captures the screen on a background thread and
    streams the averaged colour to a sink (BLE write) through ``ColorStreamEngine``.

    The capture thread emits :attr:`color_sampled`; that signal is connected (on the
    main thread) to the engine and can also drive a live UI preview. Capture errors
    surface via :attr:`failed`.
    """

    # final colour → engine/BLE, carrying the session token and frame id that
    # produced it so a drop can be attributed to the right frame of the right run
    color_sampled = Signal(int, int, int, int, int)
    # One ScreenSample. Emitted for every frame whether or not this controller
    # is the one writing to the strip — that is what lets a composer use the
    # screen as a base while something else owns the output.
    screen_sampled = Signal(object)
    _capture_error = Signal(object, str)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        # ~10 sends/sec is the sweet spot for these BLE controllers; the engine
        # coalesces and the BLE layer drops frames when busy, so the link never
        # backs up.
        self._engine = ColorStreamEngine(self, send_interval_ms=100)
        self._options = AmbientOptions()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._session_lock = threading.Lock()
        self._metrics = LiveSyncMetrics()
        self._token = 0
        # The last completed frame as one record: the options that produced it
        # and the colours they produced. Kept together and replaced in a single
        # assignment, because reading the settings from the live options and the
        # colour from the last frame lets the report pair a colour with settings
        # that never made it. Written on the capture thread, read on the UI one.
        # (options, raw, final, raw zones, final zones); the zones are None for one colour.
        self._last_sample: tuple | None = None
        self._sink: Callable[[int, int, int, int, int], bool] | None = None
        # A write's result can come back on the BLE thread, or inline on this
        # one if the future was already done. Either way it must not be recorded
        # before the write it belongs to. The pair being handed over is named,
        # not merely flagged: a bare "submitting" flag swallows the result of a
        # previous command that happens to finish at the same moment.
        self._result_lock = threading.Lock()
        self._registering: tuple[int, int] | None = None
        self._held: bool | None = None
        self.color_sampled.connect(self._accept_sample)
        self._capture_error.connect(self._deliver_error)
        self._engine.frame_coalesced.connect(self._on_frame_coalesced)

    def options(self) -> AmbientOptions:
        return self._options

    def accepts_sample(self, sample: ScreenSample) -> bool:
        return bool(self._token) and sample.session_token == self._token

    def configure(self, **changes) -> None:
        # Just swap the immutable options — the capture thread notices and
        # re-resolves. The engine stays in passthrough; the TemporalFilter is the
        # only smoother for ambient.
        self._options = replace(self._options, **changes)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def owns_output(self) -> bool:
        """Whether this controller is the one writing to the strip."""
        return self._engine.is_running()

    def start(
        self,
        sink: Callable[[int, int, int, int, int], bool],
        initial: tuple[int, int, int] = (0, 0, 0),
    ) -> None:
        """Begin syncing. ``sink`` writes a frame's colour to the strip and says
        whether the write was accepted; it is given the frame's token and id so
        it can report the outcome back through :meth:`command_finished`."""
        return self._begin(sink, initial)

    def start_listening(self, initial: tuple[int, int, int] = (0, 0, 0)) -> int:
        """Capture the screen without writing to the strip.

        Returns the session token every sample of this run will carry. Named
        apart from :meth:`start` rather than made a default argument: the
        difference is whether this controller drives the strip, and a forgotten
        sink would be a working screen sync gone quiet with nothing raising.
        """
        self._begin(None, initial)
        return self._token

    def _begin(
        self,
        sink: Callable[[int, int, int, int, int], bool] | None,
        initial: tuple[int, int, int] = (0, 0, 0),
    ) -> None:
        if self.is_running():
            return
        # Passthrough: with easing off, the engine follows the target instantly
        # and only enforces the BLE send-rate cap, so the colour is never
        # smoothed twice (the TemporalFilter owns easing). Seed it with the
        # strip's current colour so no black frame is sent before the first
        # captured one.
        self._sink = sink
        if sink is not None:
            self._engine.set_smoothing(1.0)
            self._engine.start(self._deliver, initial=initial, labelled_sink=True)
        # A failed worker may have exited before Qt delivers its error. Even
        # without an explicit stop, the next run needs a distinct identity.
        if self._thread is not None or self._stop.is_set():
            self._stop = threading.Event()
        # Opened before the thread exists, so the very first frame already has a
        # session to belong to. The previous run's sample goes with it: a session
        # that fails before its first frame must not show the colour of the last
        # one that worked.
        self._last_sample = None
        self._token = self._metrics.start(time.monotonic())
        thread = threading.Thread(
            target=self._run, args=(initial, self._token, self._stop), name="AmbientCapture", daemon=True
        )
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        # A grab may still be blocked in the display driver. Never wait for it
        # on the GUI thread or reuse its stop event for the next run.
        with self._session_lock:
            self._stop.set()
            self._stop = threading.Event()
            self._thread = None
        self._engine.stop()
        self._metrics.stop(time.monotonic())
        self._token = 0

    def _deliver_error(self, stop: threading.Event, reason: str) -> None:
        if stop is self._stop:
            self.failed.emit(reason)

    def live_sync_report(self) -> LiveSyncReport:
        """The current session's numbers, or the last finished one's."""
        return self._metrics.report(time.monotonic())

    def live_sync_settings(self) -> dict:
        """The settings of the last completed frame, and its colours.

        Kept next to the numbers because a "wrong colour" report is otherwise
        unfalsifiable: the same frame is a muted lilac on one profile and a
        saturated blue on another, and full screen versus centre turns a sunset
        into a sky.

        Deliberately the *sample's* settings and not the current ones. The
        profile can be changed while syncing, and after a stop, so reading the
        live options would pair the colour of one run with the settings of
        another and make the report describe something that never happened.
        Survives the stop, like the report itself.
        """
        sample = self._last_sample
        if sample is None:
            return {"sampled": False}
        options, raw, final, raw_zones, zones = sample
        settings = {
            "sampled": True,
            "profile": options.profile_id,
            "region": options.region,
            "monitor": options.monitor_index,
            "intensity": options.intensity,
            "smoothness": options.smoothness,
            "raw_rgb": raw,
            "final_rgb": final,
        }
        if zones is not None:
            # Two halves are two colours; the left one alone would describe half
            # of what the strip was given. Screen order, before any swap.
            settings.update(layout="zones", raw_zones=raw_zones, final_zones=zones)
        return settings

    def _accept_sample(self, r: int, g: int, b: int, token: int, frame_id: int) -> None:
        """The gate between the capture thread and the strip.

        A queued signal emitted just before a stop can be delivered after the
        next run has begun. Without this check that stale colour would replace
        the current one and be written to the strip — the token would keep the
        numbers honest while the light showed the wrong thing.
        """
        if not token or token != self._token:
            return
        self._engine.set_target(r, g, b, token, frame_id)

    def _deliver(self, r: int, g: int, b: int, token: int, frame_id: int) -> bool:
        """Hand a frame's colour to the BLE layer and count what happened.

        Submitted means accepted by that layer, not "a frame was ready". The
        link refuses a write while an earlier one is still going, and counting
        those would report a send rate the strip never saw.

        A result can arrive before this call returns — a future that is already
        done runs its callback inline, on this very thread. Results are held
        while the write is being handed over and applied after it is counted, so
        a snapshot can never show a success for a command not yet submitted.
        """
        with self._result_lock:
            self._registering = (token, frame_id)
            self._held = None
        try:
            accepted = self._sink(r, g, b, token, frame_id)
        except BaseException:
            with self._result_lock:
                self._registering = None
                self._held = None
            raise

        now = time.monotonic()
        with self._result_lock:
            held = self._held
            self._held = None
            if accepted:
                # Counted under the same lock that holds this pair's result, so
                # a BLE thread cannot slip a terminal result in between the sink
                # returning and the command existing.
                self._metrics.command_submitted(token, now)
            else:
                # Nothing was submitted, so no result for this pair can be real.
                # Only this pair's is discarded; other commands are untouched.
                held = None
            self._registering = None

        if accepted:
            if held is not None:
                self._record_result(token, held, now)
            return True
        self._metrics.link_rejected(token, now)
        return False

    def command_finished(self, token: int, frame_id: int, ok: bool) -> None:
        """The outcome of one accepted write. Called on the BLE loop thread.

        The token comes back with the result rather than being read from the
        controller: a write submitted just before a stop finishes afterwards,
        and the session it belonged to is the one that should carry it — which
        for an ended session means nowhere.
        """
        with self._result_lock:
            if self._registering == (token, frame_id):
                # This very command is still being handed over. Hold its result
                # until it has been counted as submitted.
                self._held = ok
                return
        # Any other command's result — including one that finished while this
        # attempt was being refused — is applied now. Buffering by "a submit is
        # in progress" rather than by which pair would lose it entirely.
        self._record_result(token, ok, time.monotonic())

    def _record_result(self, token: int, ok: bool, now: float) -> None:
        if ok:
            self._metrics.command_succeeded(token, now)
        else:
            self._metrics.command_failed(token, now)

    def note_reconnect(self) -> None:
        """The strip dropped out and came back while syncing."""
        self._metrics.reconnected(self._token)

    def _on_frame_coalesced(self, token: int, frame_id: int) -> None:
        self._metrics.frame_coalesced(token, frame_id)

    def stream_error_count(self) -> int:
        return self._engine.error_count()

    def last_stream_error(self) -> str:
        return self._engine.last_error()

    def _run(self, initial: tuple[int, int, int], token: int, stop: threading.Event | None = None) -> None:
        stop = self._stop if stop is None else stop
        try:
            import mss
        except Exception as exc:
            self._metrics.capture_failed(token, time.monotonic())
            self._capture_error.emit(stop, f"screen_capture_unavailable: {exc}")
            return
        try:
            # The temporal filter lives on the capture thread and is seeded with
            # the strip's current colour, so the very first frame is rate-limited
            # too. Its config is updated in place (keeping .last) when the profile
            # or a slider changes — never reset — so switching profile eases from
            # the current colour instead of snapping to black.
            temporal = TemporalFilter(initial=initial)
            left_temporal = TemporalFilter(initial=initial)
            right_temporal = TemporalFilter(initial=initial)
            applied: AmbientOptions | None = None
            resolved = None
            prev_t = time.monotonic()
            next_frame = prev_t
            try:
                session = mss.mss()
            except Exception as exc:
                raise _CaptureError(str(exc)) from exc
            with session as sct:
                monitors = sct.monitors
                while not stop.is_set():
                    options = self._options
                    if options is not applied:
                        resolved = resolve_configs(
                            get_profile(options.profile_id), options.intensity, options.smoothness
                        )
                        temporal.set_config(resolved.temporal)
                        left_temporal.set_config(resolved.temporal)
                        right_temporal.set_config(resolved.temporal)
                        applied = options

                    index = max(0, options.monitor_index)
                    # monitors[0] is the full virtual desktop; 1.. are physical screens.
                    monitor = monitors[index + 1] if index + 1 < len(monitors) else monitors[-1]
                    frame_started = time.monotonic()
                    try:
                        shot = sct.grab(_region_for(monitor, options.region))
                    except Exception as exc:
                        raise _CaptureError(str(exc)) from exc

                    if stop is not self._stop:
                        return
                    now = time.monotonic()
                    self._metrics.frame_captured(token, now)
                    dt = now - prev_t
                    prev_t = now

                    # ~2500 samples on a 2-D grid regardless of resolution: a full
                    # pass in pure Python holds the GIL and stalls the UI thread.
                    sample = replace(resolved.sample, sample_step=sample_step_for(shot.width, shot.height))
                    # MSS exposes the same BGRA bytes through raw without making
                    # a full-screen copy. Consume them before the next grab.
                    pixels = getattr(shot, "raw", None)
                    if pixels is None:
                        pixels = shot.bgra
                    raw_zones = zones = None
                    if options.two_zones:
                        raw_zones = extract_zones(pixels, shot.width, shot.height, sample)
                        zones = (
                            self._shape_sample(raw_zones[0], resolved.shape, left_temporal, dt),
                            self._shape_sample(raw_zones[1], resolved.shape, right_temporal, dt),
                        )
                        raw, final = raw_zones[0], zones[0]
                    else:
                        raw = extract_color(pixels, shot.width, shot.height, sample)
                        final = self._shape_sample(raw, resolved.shape, temporal, dt)
                    # One assignment: the options in scope are the ones this
                    # frame was made with, whatever the user has changed since.
                    with self._session_lock:
                        if stop is not self._stop:
                            return
                        self._last_sample = (options, raw, final, raw_zones, zones)
                    # Grab and colour work only: the wait between frames and
                    # everything BLE stay out, or a slow strip would read as slow
                    # code and the worst-frame figure would point at the wrong end.
                    done = time.monotonic()
                    frame_id = self._metrics.frame_processed(
                        token, done, frame_ms=(done - frame_started) * 1000.0
                    )
                    self.screen_sampled.emit(
                        ScreenSample(
                            session_token=token,
                            # Stamped where the frame was finished, so a composer
                            # times staleness from the picture rather than from
                            # whenever Qt got round to delivering the signal.
                            captured_at=done,
                            rgb=(final[0], final[1], final[2]),
                            frame_id=frame_id,
                            zones=zones,
                            raw_zones=raw_zones,
                            raw_rgb=raw,
                        )
                    )
                    if self._engine.is_running():
                        self.color_sampled.emit(final[0], final[1], final[2], token, frame_id)

                    # Wait out what is left of the frame period, not a fresh
                    # interval on top of the work. Pausing the full interval
                    # after every frame made the real rate work + interval:
                    # 25 ms of colour work under a 50 ms period ran at 13 fps
                    # instead of 20, and the report then blamed the sampling.
                    period = max(_MIN_FRAME_PERIOD, options.interval_s)
                    next_frame += period
                    delay = next_frame - time.monotonic()
                    if delay <= 0.0:
                        # Behind schedule. Start the period fresh rather than
                        # firing the missed frames back to back, which would
                        # burst at the strip and then stall again.
                        next_frame = time.monotonic()
                        delay = _CATCH_UP_YIELD
                    stop.wait(delay)
        except _CaptureError as exc:  # the screen refused to be read
            self._metrics.capture_failed(token, time.monotonic())
            if stop is self._stop:
                self._capture_error.emit(stop, str(exc))
        except Exception as exc:  # our own colour code raised
            # Not charged to capture: a bug in the filter or the colour maths
            # reported as "screen capture failed" sends everyone looking at
            # drivers and permissions instead of at this application.
            self._metrics.processing_failed(token, time.monotonic())
            if stop is self._stop:
                self._capture_error.emit(stop, str(exc))

    @staticmethod
    def _shape_sample(raw, shape, temporal, dt):
        shaped = shape_color(
            raw,
            saturation=shape.saturation,
            gamma=shape.gamma,
            min_brightness=shape.min_brightness,
            max_brightness=shape.max_brightness,
            min_saturation=shape.min_saturation,
        )
        return temporal.push(shaped, dt)
