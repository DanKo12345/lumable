"""Stateless frequency analysis, independent of Qt and the capture backend."""

from __future__ import annotations

from functools import lru_cache

CLIP_LEVEL = 0.99


@lru_cache(maxsize=8)
def _analysis_kernels(n: int, samplerate: int):
    """Cache slice boundaries so each band is a view, not a boolean-index copy."""
    import numpy as np

    window = np.hanning(n).astype(np.float32)
    freqs = np.fft.rfftfreq(n, d=1.0 / samplerate)
    low, bass, mid, high = np.searchsorted(freqs, (20.0, 250.0, 2000.0, 16000.0))
    return window, slice(low, bass), slice(bass, mid), slice(mid, high)


def analyze_block(samples, samplerate: int) -> tuple[float, float, float, float]:
    """Return ``(bass, mid, treble, rms)`` for one audio block.

    ``samples`` is a 1-D mono or 2-D (frames, channels) array of floats in
    roughly ``[-1, 1]``; stereo is downmixed. A Hann window + real FFT split the
    magnitude spectrum into bass (20-250 Hz), mid (250-2000 Hz) and treble
    (2-16 kHz) sums, alongside the block RMS. Computation is float32 and reuses
    cached window/slices to keep CPU low. numpy is imported lazily so the module
    loads even where numpy isn't installed (matching the ambient/mss pattern);
    the function is pure given numpy, so it's unit-testable.
    """
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32)
    if not arr.size:
        return (0.0, 0.0, 0.0, 0.0)
    if arr.ndim != 2 or arr.shape[1] == 1:
        mono = arr.reshape(-1)
    elif arr.shape[1] == 2:
        mono = arr[:, 0] + arr[:, 1]
        mono *= 0.5
    else:
        mono = arr.mean(axis=1)
    n = mono.size
    rms = float(np.sqrt(np.mean(mono * mono)))
    window, bass_band, mid_band, treble_band = _analysis_kernels(n, samplerate)
    spectrum = np.abs(np.fft.rfft(mono * window))
    return (
        float(spectrum[bass_band].sum()),
        float(spectrum[mid_band].sum()),
        float(spectrum[treble_band].sum()),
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
