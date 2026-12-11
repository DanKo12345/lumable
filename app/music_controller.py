from __future__ import annotations

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache
from time import monotonic

from PySide6.QtCore import QObject, Signal

from app.color_stream import ColorStreamEngine
from app.music_analysis import LEVEL_CEILING, LoudnessReference, MusicAnalyzer, MusicSyncReport
from app.music_calibration import NoiseSample
from app.music_color import DEFAULT_BAND_COLORS, bands_to_rgb
from app.music_gate import GATE_DB_MAX, rms_for_db
from app.onset_detection import OnsetAgreement, SuperFluxOnset

MIN_BEAT_RATIO = 1.08
MAX_BEAT_RATIO = 1.48
CAPTURE_RETRY_DELAYS = (1.0, 2.0, 4.0)

# Who may hold the capture open. A set of names rather than a count, so the same
# holder asking twice cannot keep a device open that nobody needs any more.
OWNER_PREVIEW = "preview"
OWNER_FUSION = "fusion"
OWNER_OUTPUT = "output"
# Measuring the room for the microphone gate. Its own name, so ending a sound
# check can never release a calibration's hold on the capture, or the reverse.
OWNER_CALIBRATION = "calibration"
CAPTURE_OWNERS = frozenset({OWNER_PREVIEW, OWNER_FUSION, OWNER_OUTPUT, OWNER_CALIBRATION})
# A sample this close to full scale means the source is clipping.
CLIP_LEVEL = 0.99
# How long a stop waits for the capture thread to hand the device back.
CAPTURE_STOP_TIMEOUT_S = 1.5
# The loudest manual gate the slider can ask for. The cap sits at the slider's
# end rather than inside its range, so the handle and the gate never part.
_MAX_MANUAL_GATE_RMS = rms_for_db(GATE_DB_MAX)


def beat_ratio_for_sensitivity(value: float) -> float:
    """Map an intuitive 0..100 sensitivity to the detector's onset ratio.

    A higher sensitivity means a smaller rise above the learned bass share is
    enough. The midpoint reproduces the detector's established 1.28 threshold.
    """
    sensitivity = max(0.0, min(100.0, float(value))) / 100.0
    return MAX_BEAT_RATIO - sensitivity * (MAX_BEAT_RATIO - MIN_BEAT_RATIO)


@lru_cache(maxsize=8)
def _analysis_kernels(n: int, samplerate: int):
    """Hann window + per-band frequency masks for a given block size/rate.

    Cached because they only depend on ``(n, samplerate)`` — which are fixed for
    a capture session — so we build them once instead of every audio block. This
    is the bulk of the per-block CPU saving.
    """
    import numpy as np

    window = np.hanning(n).astype(np.float32)
    freqs = np.fft.rfftfreq(n, d=1.0 / samplerate)
    bass_mask = (freqs >= 20.0) & (freqs < 250.0)
    mid_mask = (freqs >= 250.0) & (freqs < 2000.0)
    treble_mask = (freqs >= 2000.0) & (freqs < 16000.0)
    return window, bass_mask, mid_mask, treble_mask


def analyze_block(samples, samplerate: int) -> tuple[float, float, float, float]:
    """Return ``(bass, mid, treble, rms)`` for one audio block.

    ``samples`` is a 1-D mono or 2-D (frames, channels) array of floats in
    roughly ``[-1, 1]``; stereo is downmixed. A Hann window + real FFT split the
    magnitude spectrum into bass (20-250 Hz), mid (250-2000 Hz) and treble
    (2-16 kHz) sums, alongside the block RMS. Computation is float32 and reuses
    cached window/masks to keep CPU low. numpy is imported lazily so the module
    loads even where numpy isn't installed (matching the ambient/mss pattern);
    the function is pure given numpy, so it's unit-testable.
    """
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32)
    mono = arr.mean(axis=1) if arr.ndim == 2 else arr.reshape(-1)
    n = mono.size
    if n == 0:
        return (0.0, 0.0, 0.0, 0.0)
    rms = float(np.sqrt(np.mean(mono * mono)))
    window, bass_mask, mid_mask, treble_mask = _analysis_kernels(n, samplerate)
    spectrum = np.abs(np.fft.rfft(mono * window))
    return (
        float(spectrum[bass_mask].sum()),
        float(spectrum[mid_mask].sum()),
        float(spectrum[treble_mask].sum()),
        rms,
    )


def is_clipped(samples) -> bool:
    """Whether any channel of the raw block reached full scale.

    Judged before the channels are mixed down: a left channel at +1 and a right
    one at -1 average to silence, and the source is clipping all the same.
    """
    import numpy as np

    try:
        arr = np.asarray(samples, dtype=np.float32)
    except (TypeError, ValueError):
        return False
    if arr.size == 0:
        return False
    return float(np.max(np.abs(arr))) >= CLIP_LEVEL


def list_audio_outputs() -> list[str]:
    """Names of the system's audio output devices (speakers), or [] if audio
    capture isn't available. Used to let the user pick which output's loopback
    the music reactivity listens to."""
    try:
        import soundcard as sc

        return [speaker.name for speaker in sc.all_speakers()]
    except Exception:
        return []


def list_audio_inputs() -> list[str]:
    """Names of real microphones (recording devices) via sounddevice, or [] if
    unavailable. Enumerated with the same backend that captures them (PortAudio),
    so the names always match what can actually be opened."""
    try:
        import sounddevice as sd

        seen: set[str] = set()
        names: list[str] = []
        for dev in sd.query_devices():
            if int(dev.get("max_input_channels", 0)) <= 0:
                continue
            name = str(dev.get("name", "")).strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
        return names
    except Exception:
        return []


@dataclass(frozen=True)
class MusicOptions:
    samplerate: int = 48000
    blocksize: int = 1024
    # Where to listen: "system" captures the PC's audio (speaker loopback),
    # "mic" captures a real microphone (sound in the room).
    source: str = "system"
    # The chosen device for the current source: a speaker name in "system" mode,
    # a microphone name in "mic" mode. Empty = that source's system default.
    device_name: str = ""
    saturation: float = 1.4
    smoothing: float = 0.5
    floor_brightness: float = 0.06
    # Per-band colours (bass, mid, treble); defaults to red/green/blue.
    band_colors: tuple = DEFAULT_BAND_COLORS
    # Auto-gain: the band ceiling decays each block so the colour adapts to the
    # current track loudness instead of needing a manual sensitivity slider.
    agc_decay: float = 0.92
    # Reaction speed: how fast the band/level energies follow the audio (EMA
    # factor, 0..1). Low = slow, calm glide; high = snappy/instant.
    reactivity: float = 0.35
    # Beat detection: a bass-energy onset briefly pops the brightness so the
    # strip punches on the beat instead of only tracking volume. ``beat_strength``
    # 0 disables it; sensitivity is how far above the running average counts as a
    # beat; decay is how fast the pop fades.
    beat_strength: float = 0.4
    beat_sensitivity: float = 1.28
    beat_decay: float = 0.82
    # Manual noise gate, as a block RMS: a block at or below it is silence, so
    # faint room noise and hiss don't make the strip react (useful for the mic).
    # The card always sets its own from the decibel slider; this default is the
    # value the old default fraction stood for, so the engine behaves as before.
    noise_gate_rms: float = 0.02


@dataclass(frozen=True)
class MusicModulationSample:
    """One block of sound, described for whoever composes the frame.

    Carries its own time and the run it belongs to, because neither can be
    recovered by the receiver. Qt may deliver a queued signal later than it was
    emitted, and a composer timing staleness from *arrival* would keep calling a
    late block fresh — the one measurement that has to be right for silence to
    look like silence. And a block emitted just before a stop can arrive after
    the next start, so the token says which run it came from and a composer
    holding a different one drops it rather than mixing two sessions.
    """

    session_token: int = 0
    captured_at: float = 0.0
    level: float = 0.0
    beat_envelope: float = 0.0
    # Which beat the envelope belongs to. A composer holding a peak until it has
    # been shown needs to know whether the value it is holding is still the same
    # beat or has been overtaken by a newer one — a decaying envelope cannot say.
    beat_id: int = 0
    block_seconds: float = 0.05


@dataclass(frozen=True)
class BlockResult:
    """What one audio block turned out to be, in both currencies.

    The colour is music reactivity's own answer. The other two are what Fusion
    asks for, and they are deliberately not the same numbers: ``level`` has no
    beat mixed into it and ``beat_envelope`` is the bare onset, because the beat
    slider is applied by whoever composes the frame. Handing over a level that
    already contains a beat would mean the impulse is aimed twice.
    """

    rgb: tuple[int, int, int]
    level: float = 0.0
    beat_envelope: float = 0.0
    beat_id: int = 0
    # What the band meters show: the band weights exactly as bands_to_rgb got
    # them, whether the gate called the block silence, and whether a channel
    # reached full scale before the channels were mixed down.
    bands: tuple[float, float, float] = (0.0, 0.0, 0.0)
    silent: bool = True
    clipped: bool = False
    # The raw block RMS — the number the gate judged, before any smoothing.
    rms: float = 0.0
    # The level bands_to_rgb brightened the colour by: the loudness with the
    # beat folded in. ``level`` above stays without it, for Fusion.
    color_level: float = 0.0


@dataclass(frozen=True)
class MeterReading:
    """One block as the band meters show it, published whole.

    The capture thread replaces the reference and the interface reads the
    latest when it draws. Nothing is queued, so a busy window skips blocks
    instead of piling them up, and the capture never waits on the interface.

    ``bass``/``mid``/``treble`` are what ``bands_to_rgb`` receives, after the
    reaction smoothing and the shared band peak, so the meters show what the
    colour is made of rather than raw spectrum sums.
    """

    session_token: int = 0
    captured_at: float = 0.0
    bass: float = 0.0
    mid: float = 0.0
    treble: float = 0.0
    level: float = 0.0
    silent: bool = True
    clipped: bool = False
    beat_id: int = 0
    # The raw block RMS the gate judged. Unlike ``level`` it is not zero in
    # silence, which is exactly when the room's noise has to be seen.
    rms: float = 0.0
    # How bright the reaction made the colour this block: the loudness with
    # the beat folded in, exactly as bands_to_rgb received it. ``level`` stays
    # the loudness alone, which is what Fusion composes with.
    color_level: float = 0.0


SHADOW_ONSET_ENV = "LUMABLE_ONSET_SHADOW"


def shadow_onset_enabled() -> bool:
    """Whether the experimental onset detector should run alongside the real one.

    An environment variable rather than a setting: it is a diagnostic for
    comparing two detectors on one piece of music, not a choice anybody using
    the light should be asked to make. Read at each start, so a session can be
    run with it and the next one without.
    """
    return os.environ.get(SHADOW_ONSET_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


class MusicController(QObject):
    """Listens to sound. Owning the strip is a separate decision.

    Capture runs on a background thread and every block produces two things: a
    colour, and a description of the sound as loudness and onset. Which of those
    leaves the controller depends on how it was started.

    :meth:`start_output` is music reactivity as it always was — driving the
    strip through its own :class:`ColorStreamEngine`.

    :meth:`start_listening` listens and nothing more: the engine never starts,
    no colour is emitted, and the only output is :attr:`modulation_sampled`.
    That is what "screen colour, music brightness" needs, and it is the thing
    the old design could not do — analysing the sound and owning the strip were
    one act, so the analysis stopped the moment anything else took the line.

    Two named methods rather than one with an optional sink: the difference
    between them is whether this controller drives the strip, and a forgotten
    argument would turn a working music mode into a silent one with nothing
    raising anywhere.

    No colour is emitted while listening only. A colour nobody is meant to send
    is exactly the sort of thing that quietly grows a second path to the strip.
    """

    color_sampled = Signal(int, int, int)
    _capture_color = Signal(int, int, int, int)
    _capture_error = Signal(int, str)
    # One MusicModulationSample. Sent whole rather than as loose numbers so the
    # time and the run cannot be separated from the measurement in transit.
    modulation_sampled = Signal(object)
    failed = Signal(str)
    recovery_changed = Signal(int, bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        # Music wants a snappier feel than ambient, but the BLE link still caps
        # out ~15-20 writes/sec, so the engine coalesces to a safe rate.
        self._engine = ColorStreamEngine(self, send_interval_ms=60)
        self._options = MusicOptions()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._band_peak = 1e-6
        self._ema: list[float] | None = None
        # One source's idea of silence and of a beat. Reset whenever the source
        # changes or capture restarts — see _reset_analysis.
        self._analyzer = MusicAnalyzer()
        # How far quiet system music is lifted. Reset with the analyser.
        self._loudness = LoudnessReference()
        # Runs beside the working detector and drives nothing. Counted so a run
        # on real music can be compared with what the strip actually did, before
        # anything is swapped over.
        #
        # Off unless asked for. It costs a second window, real FFT and frequency
        # table on every audio block — the working path has already computed its
        # own and caches them — and it buys the person listening nothing at all,
        # because no light depends on it. Kept reachable so the comparison can
        # still be run, and out of everyone else's way until it is.
        self._shadow_onset_enabled = shadow_onset_enabled()
        self._onset = SuperFluxOnset()
        self._onset_agreement = OnsetAgreement()
        # Started in the mode of the source it is about to listen to.
        self._reset_analysis()
        # Bumped by every start, so a block emitted just before a stop can be
        # recognised as belonging to the previous run and dropped.
        self._session_token = 0
        self._started_at: float | None = None
        self._stopped_at: float | None = None
        # Who is holding the capture open; see acquire().
        self._owners: set[str] = set()
        self._meter = MeterReading()
        # A measurement of the room, fed every block while it lasts.
        self._noise_sample: NoiseSample | None = None
        self._capture_color.connect(self._accept_color)
        self._capture_error.connect(self._on_capture_failed)

    def options(self) -> MusicOptions:
        return self._options

    def configure(self, **changes) -> None:
        previous = self._options
        self._options = replace(self._options, **changes)
        if self._options.source != previous.source or self._options.device_name != previous.device_name:
            # A microphone's floor describes a room and a loopback's a silent
            # digital line. Carrying one into the other leaves the strip either
            # deaf or twitching, so the history goes with the source.
            self._reset_analysis()
        if "smoothing" in changes:
            self._engine.set_smoothing(self._options.smoothing)

    def _reset_analysis(self, *, preserve_beat_id: bool = False) -> None:
        """Forget everything learned about the signal.

        Called on every start and on a capture failure, and by the UI when the
        source changes: a microphone's floor describes a room and a loopback's
        describes a silent digital line, so carrying one into the other leaves
        the strip either deaf or twitching.
        """
        self._band_peak = 1e-6
        self._ema = None
        self._analyzer.reset(preserve_beat_id=preserve_beat_id, digital=self._options.source != "mic")
        self._loudness.reset()
        self._onset.reset()
        self._onset_agreement.reset()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def owns_output(self) -> bool:
        """Whether this controller is the one writing to the strip."""
        return self._engine.is_running()

    def session_token(self) -> int:
        """Which run is current. Every start gets a new one."""
        return self._session_token

    def start_output(self, sink: Callable[[int, int, int], None]) -> int:
        """Listen, and drive the strip with the colour — music reactivity.

        Returns the session token every sample of this run will carry.
        """
        return self.acquire(OWNER_OUTPUT, sink)

    def start_listening(self) -> int:
        """Listen only, for Fusion to compose with. Nothing reaches the strip."""
        return self.acquire(OWNER_FUSION)

    def owners(self) -> frozenset[str]:
        """Who is holding the capture open. Nobody, once its thread has ended."""
        if not self.is_running():
            return frozenset()
        return frozenset(self._owners)

    def acquire(self, owner: str, sink: Callable[[int, int, int], None] | None = None) -> int:
        """Hold the capture open for ``owner``, opening the device if nobody has.

        Asking again under the same name changes nothing. The output owner also
        starts the stream to the strip, and only that when the device is already
        open for someone else: turning the reaction on during a sound check
        neither reopens the device nor forgets the room it has learned.

        Returns the session token of the capture now running.
        """
        if owner not in CAPTURE_OWNERS:
            raise ValueError(f"Unknown capture owner: {owner!r}")
        if owner == OWNER_OUTPUT and sink is None:
            raise ValueError("The output owner needs a sink to write the strip to")
        if not self.is_running():
            # Whatever the set still says, a thread that is not running holds
            # nothing open: a final failure must not leave phantom owners.
            self._owners.clear()
            self._open_session()
        self._owners.add(owner)
        if owner == OWNER_OUTPUT and not self._engine.is_running():
            self._engine.set_smoothing(self._options.smoothing)
            self._engine.start(sink, initial=(0, 0, 0))
        return self._session_token

    def release(self, owner: str) -> None:
        """Let go for ``owner``. The last one out closes the device.

        The output owner leaving stops the stream to the strip and nothing else:
        a sound check or Fusion still listening keeps the device open.
        """
        if owner not in self._owners:
            return
        self._owners.discard(owner)
        if owner == OWNER_OUTPUT:
            self._engine.stop()
        if not self._owners:
            self._close_session()

    def restart_capture(self) -> int:
        """Reopen the device for the owners it has: a new source or device.

        One capture thread is replaced by one capture thread; who holds it and
        whether the strip is being written stay as they were. It is a new
        session, so it gets a new token.

        Returns 0 when nothing was reopened: nobody held the capture, or the old
        thread would not let go of the device in time — a read stuck in the
        driver. Nothing is opened beside a stuck capture, and it counts as lost:
        its owners are dropped and the strip stream stops, so no caller goes on
        believing the sound came back.
        """
        owners = set(self.owners())
        if not owners:
            return 0
        if not self._close_session():
            self._owners.clear()
            self._engine.stop()
            return 0
        self._owners = owners
        self._open_session()
        return self._session_token

    def stop(self) -> None:
        """Close the capture for everyone: shutting down, or the device is gone."""
        self._owners.clear()
        self._close_session()
        self._engine.stop()

    def meter_reading(self) -> MeterReading:
        """The latest block as the band meters show it. Read, never waited on."""
        return self._meter

    def begin_noise_sample(self) -> NoiseSample:
        """Start measuring the room on the capture now running.

        Every block of this session goes in, not the one the interface happens
        to see on its tick, and a restarted capture — a new session — feeds a
        new sample rather than this one.
        """
        sample = NoiseSample(self._session_token)
        self._noise_sample = sample
        return sample

    def end_noise_sample(self) -> None:
        self._noise_sample = None

    def _open_session(self) -> None:
        if self.is_running():
            # A thread that did not finish stopping in time still has the
            # device. Opening beside it would be two captures of one device.
            return
        self._reset_analysis()
        self._session_token += 1
        self._meter = MeterReading(session_token=self._session_token)
        self._started_at = monotonic()
        self._stopped_at = None
        self._stop.clear()
        thread = threading.Thread(target=self._run, name="MusicCapture", daemon=True)
        self._thread = thread
        thread.start()

    def _close_session(self) -> bool:
        """Stop the capture thread. Whether it actually let go of the device."""
        # Noted before the thread is asked to stop, so the reported length is
        # the run rather than however long the join took.
        self._stopped_at = monotonic()
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=CAPTURE_STOP_TIMEOUT_S)
        if thread is not None and not thread.is_alive():
            self._thread = None
        return self._thread is None

    def _accept_color(self, token: int, red: int, green: int, blue: int) -> None:
        if token != self._session_token or self._stop.is_set() or not self._engine.is_running():
            return
        self._engine.set_target(red, green, blue)
        self.color_sampled.emit(red, green, blue)

    def _on_capture_failed(self, token: int, reason: str) -> None:
        # Check at delivery, before either the engine or the UI sees the error.
        if token != self._session_token or self._stop.is_set():
            return
        self._owners.clear()
        self._engine.stop()
        self.failed.emit(reason)

    def music_report(self) -> MusicSyncReport:
        """Numbers for the diagnostics block. No audio, no device names.

        Survives a stop the way the Live Sync report does, so a report exported
        after switching music off still describes the run being asked about.
        """
        stats = self._analyzer.stats
        comparison = self._onset_agreement.totals(monotonic() * 1000.0)
        started = self._started_at
        ended = self._stopped_at if self._stopped_at is not None else monotonic()
        return MusicSyncReport(
            source=self._options.source,
            seconds=round(max(0.0, ended - started), 1) if started is not None else 0.0,
            noise_floor=round(stats.noise_floor, 5),
            beats=stats.beats,
            silent_blocks=stats.silent_blocks,
            blocks=stats.blocks,
            peak_level=round(stats.peak_level, 3),
            onset_blocks=self._onset.stats.blocks,
            onset_matched=comparison.matched,
            onset_shadow_only=comparison.shadow_only,
            onset_old_only=comparison.old_only,
            onset_candidates=comparison.shadow_candidates,
        )

    def stream_error_count(self) -> int:
        return self._engine.error_count()

    def last_stream_error(self) -> str:
        return self._engine.last_error()

    @staticmethod
    def _resolve_speaker(sc, device_name: str):
        """Pick the chosen output device, falling back to the system default."""
        name = (device_name or "").strip()
        if name:
            try:
                return sc.get_speaker(name)
            except Exception:
                for speaker in sc.all_speakers():
                    if name in (getattr(speaker, "id", ""), speaker.name):
                        return speaker
        return sc.default_speaker()

    @classmethod
    def _open_recorder_source(cls, sc, options: MusicOptions):
        """The soundcard loopback device for the chosen speaker (system audio).

        Real microphones are captured via sounddevice instead (see
        :meth:`_open_mic_reader`) — soundcard's WASAPI path asserts on many input
        devices, while it handles speaker loopback reliably."""
        speaker = cls._resolve_speaker(sc, options.device_name)
        return sc.get_microphone(speaker.name, include_loopback=True)

    @staticmethod
    def _open_recorder(source_device, options: MusicOptions):
        """Open a recorder, retrying with simpler args. Some real microphones
        assert inside soundcard when a samplerate/blocksize they don't support is
        forced, so fall back to the device's own defaults instead of failing."""
        # soundcard requires an explicit samplerate; some real microphones also
        # assert unless the channel count is stated. Try a few combos and use the
        # first that opens, so the mic path is robust across devices/drivers.
        attempts = (
            {"samplerate": options.samplerate, "blocksize": options.blocksize},
            {"samplerate": options.samplerate, "channels": 1},
            {"samplerate": options.samplerate, "blocksize": options.blocksize, "channels": 1},
            {"samplerate": options.samplerate},
        )
        errors: list[str] = []
        for kwargs in attempts:
            recorder = None
            try:
                recorder = source_device.recorder(**kwargs)
                recorder.__enter__()
                return recorder
            except Exception as exc:  # probe the next arg combo
                errors.append(f"{tuple(kwargs) or 'defaults'}:{type(exc).__name__}")
                if recorder is not None:
                    try:
                        recorder.__exit__(None, None, None)
                    except Exception:
                        pass
        raise RuntimeError("recorder_open_failed (" + "; ".join(errors) + ")")

    @staticmethod
    def _resolve_sd_input(sd, device_name: str):
        """Index of the chosen sounddevice input device, or None for the default."""
        name = (device_name or "").strip()
        if not name:
            return None
        try:
            for index, dev in enumerate(sd.query_devices()):
                if int(dev.get("max_input_channels", 0)) > 0 and name in str(dev.get("name", "")):
                    return index
        except Exception:
            return None
        return None

    def _open_loopback_reader(self, options: MusicOptions):
        """(read, close, samplerate) for the PC's own audio via speaker loopback."""
        try:
            import soundcard as sc
        except Exception as exc:
            raise RuntimeError(f"audio_capture_unavailable: {exc}") from exc
        source_device = self._open_recorder_source(sc, options)
        recorder = self._open_recorder(source_device, options)

        def read(numframes: int):
            return recorder.record(numframes=numframes)

        def close() -> None:
            try:
                recorder.__exit__(None, None, None)
            except Exception:
                pass

        return read, close, options.samplerate

    def _open_mic_reader(self, options: MusicOptions):
        """(read, close, samplerate) for a real microphone via sounddevice.

        PortAudio opens input devices reliably where soundcard's WASAPI path
        asserts. The samplerate falls back to the device default if the requested
        one isn't supported, so odd mics still work."""
        try:
            import sounddevice as sd
        except ModuleNotFoundError as exc:
            raise RuntimeError(f"mic_backend_missing: {exc}") from exc
        except Exception as exc:
            # Installed but failed to load (e.g. PortAudio DLL missing) — that's a
            # capture failure, not a missing package, so don't tell them to install it.
            raise RuntimeError(f"mic_capture_failed: sounddevice load error: {type(exc).__name__}: {exc}") from exc
        device = self._resolve_sd_input(sd, options.device_name)
        rates = [options.samplerate, 44100]
        try:
            default_sr = int(sd.query_devices(device, "input").get("default_samplerate", 0))
            if default_sr:
                rates.append(default_sr)
        except Exception:
            pass
        stream = None
        rate_used = 0
        errors: list[str] = []
        for rate in dict.fromkeys(r for r in rates if r):
            candidate = None
            try:
                candidate = sd.InputStream(
                    device=device, channels=1, samplerate=int(rate),
                    blocksize=options.blocksize, dtype="float32",
                )
                candidate.start()
            except Exception as exc:  # try the next samplerate
                errors.append(f"{rate}:{type(exc).__name__}")
                if candidate is not None:
                    try:
                        candidate.close()
                    except Exception:
                        pass
                continue
            stream = candidate
            rate_used = int(rate)
            break
        if stream is None:
            raise RuntimeError("mic_open_failed (" + "; ".join(errors) + ")")

        def read(numframes: int):
            data, _overflow = stream.read(numframes)
            return data

        def close() -> None:
            try:
                stream.stop()
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        return read, close, rate_used

    def _capture_error_reason(self, exc: Exception) -> str:
        """Tag the failure so the UI can show the right message; keep the class
        name because some WASAPI/soundcard errors carry an empty message."""
        text = str(exc)
        for prefix in ("audio_capture_unavailable", "mic_backend_missing"):
            if text.startswith(prefix):
                return text
        detail = text.strip()
        reason = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
        if self._options.source == "mic":
            return f"mic_capture_failed: {reason}"
        return reason

    def _shadow_onset(self, block, samplerate: int, now_ms: float, heard_beat: bool) -> None:
        """Ask the experimental detector the same block, and only count it.

        Returns immediately unless the experiment was asked for, which is what
        keeps its second spectrum off the audio path for everybody else.

        Wrapped because it must never be able to stop the music: it is an
        experiment running alongside, and a spectrum it cannot compute — no
        numpy, a block shape it did not expect — is a reason to skip it, not to
        drop a frame the strip is waiting for.
        """
        if not self._shadow_onset_enabled:
            return
        try:
            import numpy as np

            arr = np.asarray(block, dtype=np.float32)
            mono = arr.mean(axis=1) if arr.ndim == 2 else arr.reshape(-1)
            if mono.size == 0:
                return
            window = np.hanning(mono.size).astype(np.float32)
            magnitudes = np.abs(np.fft.rfft(mono * window))
            freqs = np.fft.rfftfreq(mono.size, d=1.0 / max(1, samplerate))
            # One audio block of tolerance: the two detectors read the strike
            # from different things — the change into a block, and the block's
            # own content — so the same drum can land a block apart in them.
            self._onset_agreement.set_tolerance_ms(mono.size / max(1, samplerate) * 1000.0)
            candidate = self._onset.feed(magnitudes, freqs, now_ms).onset
            self._onset_agreement.note(old=heard_beat, shadow=candidate, now_ms=now_ms)
        except Exception:
            # An experiment that cannot run is an experiment with no numbers,
            # not a broken music mode.
            return

    def _process_block(self, block, samplerate: int, options: MusicOptions) -> BlockResult:
        bass, mid, treble, rms = analyze_block(block, samplerate)
        now_ms = monotonic() * 1000.0
        # Silence and onsets are judged on the raw block: a transient does not
        # survive smoothing, and a floor learned from smoothed values would
        # chase the music instead of the room.
        reading = self._analyzer.feed(
            bass=bass,
            mid=mid,
            treble=treble,
            rms=rms,
            now_ms=now_ms,
            manual_gate=self._manual_gate(options),
            beat_ratio=options.beat_sensitivity,
        )
        self._shadow_onset(block, samplerate, now_ms, reading.beat)
        # Ease the raw energies toward each reading (EMA) so the colour glides;
        # the factor is the user's "speed": low = calm, high = snappy.
        factor = options.reactivity
        if self._ema is None:
            self._ema = [bass, mid, treble, rms]
        else:
            for i, value in enumerate((bass, mid, treble, rms)):
                self._ema[i] += (value - self._ema[i]) * factor
        bass, mid, treble, smooth_rms = self._ema
        manual_gate = self._manual_gate(options)
        level = self._analyzer.level_for(smooth_rms, manual_gate)
        # Kept before the lift and the beat: this is the loudness on its own,
        # and it is what a composer wants alongside the bare onset.
        plain_level = level
        if options.source != "mic":
            # Quiet system music is lifted for the colour only. The lift comes
            # before the beat, so a beat keeps its size, and the meters are
            # handed the same number the strip was.
            gate = self._analyzer.gate_for(manual_gate)
            self._loudness.update(smooth_rms - gate, silent=reading.silent, now_ms=now_ms)
            level = self._analyzer.level_for(smooth_rms, manual_gate, gain=self._loudness.gain(LEVEL_CEILING - gate))
        if options.beat_strength > 0.0 and level > 0.0:
            level = min(1.0, level + reading.envelope * options.beat_strength)
        # Auto-gain the bands against a slowly decaying running peak so the hue
        # reflects the *balance* of frequencies, not absolute volume.
        current = max(bass, mid, treble, 1e-6)
        self._band_peak = max(current, self._band_peak * options.agc_decay)
        scale = 1.0 / self._band_peak
        weights = (bass * scale, mid * scale, treble * scale)
        rgb = bands_to_rgb(
            *weights, level,
            colors=options.band_colors, saturation=options.saturation,
            floor_brightness=options.floor_brightness,
        )
        return BlockResult(
            rgb=rgb,
            level=plain_level,
            beat_envelope=reading.envelope,
            beat_id=reading.beat_id,
            bands=weights,
            silent=reading.silent,
            clipped=is_clipped(block),
            rms=rms,
            color_level=level,
        )

    @staticmethod
    def _frame_count(block) -> int:
        """How many frames a block actually holds, whatever container it is in."""
        try:
            shape = block.shape
        except AttributeError:
            try:
                return len(block)
            except TypeError:
                return 0
        return int(shape[0]) if shape else 0

    @staticmethod
    def _manual_gate(options: MusicOptions) -> float:
        """The microphone gate, in the RMS the analyser thinks in.

        Capped at the top of the decibel slider, so the threshold is always the
        one the handle shows.
        """
        return max(0.0, min(_MAX_MANUAL_GATE_RMS, options.noise_gate_rms))

    def _run(self) -> None:
        token = self._session_token
        for attempt in range(len(CAPTURE_RETRY_DELAYS) + 1):
            if self._stop.is_set():
                return
            try:
                self._capture_once(token, recovering=attempt > 0)
                return
            except Exception as exc:
                # Fusion keeps the same session during recovery, so beat IDs
                # must keep increasing even though the signal profile resets.
                self._reset_analysis(preserve_beat_id=True)
                if self._stop.is_set():
                    return
                reason = self._capture_error_reason(exc)
                permanent = reason.startswith(
                    ("audio_capture_unavailable", "mic_backend_missing")
                )
                if permanent or attempt == len(CAPTURE_RETRY_DELAYS):
                    self._capture_error.emit(token, reason)
                    return
                self.recovery_changed.emit(token, True)
                if self._stop.wait(CAPTURE_RETRY_DELAYS[attempt]):
                    return

    def _capture_once(self, token: int, *, recovering: bool) -> None:
        options = self._options
        if options.source == "mic":
            read, close, samplerate = self._open_mic_reader(options)
        else:
            read, close, samplerate = self._open_loopback_reader(options)
        try:
            while not self._stop.is_set():
                options = self._options
                block = read(options.blocksize)
                if self._stop.is_set():
                    return
                # Stamped here, where the sound actually arrived. A receiver
                # cannot recover this: a queued signal is timed from delivery,
                # and a late block would look like a fresh one.
                captured_at = monotonic()
                result = self._process_block(block, samplerate, options)
                # Replaced whole, never edited: the interface may be reading the
                # previous one at this moment, and it must see one block or the
                # other rather than half of each.
                self._meter = MeterReading(
                    session_token=token,
                    captured_at=captured_at,
                    bass=result.bands[0],
                    mid=result.bands[1],
                    treble=result.bands[2],
                    level=result.level,
                    silent=result.silent,
                    clipped=result.clipped,
                    beat_id=result.beat_id,
                    rms=result.rms,
                    color_level=result.color_level,
                )
                if recovering:
                    self.recovery_changed.emit(token, False)
                    recovering = False
                # The block's real length, not the one that was asked for: a
                # device is free to hand back fewer frames, and downstream
                # staleness is measured against this.
                received = self._frame_count(block)
                frames = received or options.blocksize
                sample = self._noise_sample
                if received and sample is not None and sample.session_token == token:
                    # Only what arrived: an empty block is no time in the room,
                    # whatever the rest of the pipeline assumes it held.
                    sample.add(received / max(1, samplerate), result.rms, result.clipped)
                self.modulation_sampled.emit(
                    MusicModulationSample(
                        session_token=token,
                        captured_at=captured_at,
                        level=result.level,
                        beat_envelope=result.beat_envelope,
                        beat_id=result.beat_id,
                        block_seconds=frames / max(1, samplerate),
                    )
                )
                if self._engine.is_running():
                    red, green, blue = result.rgb
                    self._capture_color.emit(token, red, green, blue)
        finally:
            close()
