from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")

from app.music_controller import (  # noqa: E402  (after importorskip)
    MusicOptions,
    beat_ratio_for_sensitivity,
)
from app.music_devices import _open_recorder_source, _resolve_sd_input  # noqa: E402
from app.music_spectrum import analyze_block  # noqa: E402

_SR = 48000
_N = 1024


def _sine(freq: float, amp: float = 0.5):
    t = np.arange(_N) / _SR
    return amp * np.sin(2 * np.pi * freq * t)


@pytest.mark.parametrize("channels", [1, 2, 6])
@pytest.mark.parametrize("rate", [8000, 48000])
def test_band_slices_match_frequency_limits_without_mutating_input(channels, rate):
    n = 2400
    samples = np.random.default_rng(42).standard_normal((n, channels), dtype=np.float32)
    samples.flags.writeable = False
    mono = samples.mean(axis=1)
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(n).astype(np.float32)))
    hz = np.fft.rfftfreq(n, 1 / rate)
    bands = [(20, 250), (250, 2000), (2000, 16000)]
    expected = tuple(float(spectrum[(hz >= low) & (hz < high)].sum()) for low, high in bands)
    assert analyze_block(samples, rate) == (*expected, float(np.sqrt(np.mean(mono * mono))))


def test_bass_tone_is_bass_dominant() -> None:
    bass, mid, treble, _rms = analyze_block(_sine(100), _SR)
    assert bass > mid and bass > treble


def test_treble_tone_is_treble_dominant() -> None:
    bass, mid, treble, _rms = analyze_block(_sine(6000), _SR)
    assert treble > bass and treble > mid


def test_silence_is_zero() -> None:
    assert analyze_block(np.zeros(_N), _SR) == (0.0, 0.0, 0.0, 0.0)


def test_rms_matches_sine_amplitude() -> None:
    *_bands, rms = analyze_block(_sine(100, amp=0.5), _SR)
    assert rms == pytest.approx(0.354, abs=0.02)  # 0.5 / sqrt(2)


def test_stereo_is_downmixed() -> None:
    stereo = np.stack([_sine(100), _sine(100)], axis=1)
    bass, mid, treble, _rms = analyze_block(stereo, _SR)
    assert bass > mid and bass > treble


def test_empty_block_is_safe() -> None:
    assert analyze_block(np.zeros((0,)), _SR) == (0.0, 0.0, 0.0, 0.0)


def test_bass_sensitivity_maps_to_a_bounded_detector_ratio() -> None:
    assert beat_ratio_for_sensitivity(-10) == pytest.approx(1.48)
    assert beat_ratio_for_sensitivity(0) == pytest.approx(1.48)
    assert beat_ratio_for_sensitivity(50) == pytest.approx(1.28)
    assert beat_ratio_for_sensitivity(100) == pytest.approx(1.08)
    assert beat_ratio_for_sensitivity(120) == pytest.approx(1.08)


class _FakeMic:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeSpeaker:
    def __init__(self, name: str) -> None:
        self.name = name
        self.id = name


class _FakeSc:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def get_microphone(self, name, include_loopback=False):
        self.calls.append(("get_microphone", name, include_loopback))
        return _FakeMic(f"loopback:{name}" if include_loopback else name)

    def default_microphone(self):
        return _FakeMic("default-mic")

    def all_microphones(self, include_loopback=False):
        return [_FakeMic("MyMic")]

    def default_speaker(self):
        return _FakeSpeaker("default-speaker")

    def all_speakers(self):
        return [_FakeSpeaker("Speakers")]

    def get_speaker(self, name):
        return _FakeSpeaker(name)


def test_system_source_uses_speaker_loopback() -> None:
    sc = _FakeSc()
    dev = _open_recorder_source(sc, MusicOptions(source="system", device_name=""))
    assert dev.name == "loopback:default-speaker"
    assert ("get_microphone", "default-speaker", True) in sc.calls


class _FakeSd:
    def __init__(self, devices: list[dict]) -> None:
        self._devices = devices

    def query_devices(self, *args, **kwargs):
        return self._devices


def test_resolve_sd_input_matches_input_by_name() -> None:
    sd = _FakeSd([
        {"name": "Speakers (Realtek)", "max_input_channels": 0},
        {"name": "Microphone (RODE NT-USB)", "max_input_channels": 1},
    ])
    # Skips the output-only device, matches the mic by substring -> its index.
    assert _resolve_sd_input(sd, "RODE") == 1


def test_resolve_sd_input_defaults_to_none() -> None:
    sd = _FakeSd([{"name": "Mic", "max_input_channels": 2}])
    assert _resolve_sd_input(sd, "") is None            # empty -> default input
    assert _resolve_sd_input(sd, "Nonexistent") is None  # no match -> default input
