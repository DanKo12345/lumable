"""Audio device discovery and capture backends. No Qt or stream ownership."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.music_controller import MusicOptions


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


def _open_recorder_source(sc, options: MusicOptions):
    """The soundcard loopback device for the chosen speaker (system audio).

    Real microphones are captured via sounddevice instead (see
    :meth:`open_mic_reader`) — soundcard's WASAPI path asserts on many input
    devices, while it handles speaker loopback reliably."""
    speaker = _resolve_speaker(sc, options.device_name)
    return sc.get_microphone(speaker.name, include_loopback=True)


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


def open_loopback_reader(options: MusicOptions):
    """(read, close, samplerate) for the PC's own audio via speaker loopback."""
    try:
        import soundcard as sc
    except Exception as exc:
        raise RuntimeError(f"audio_capture_unavailable: {exc}") from exc
    source_device = _open_recorder_source(sc, options)
    recorder = _open_recorder(source_device, options)

    def read(numframes: int):
        return recorder.record(numframes=numframes)

    def close() -> None:
        try:
            recorder.__exit__(None, None, None)
        except Exception:
            pass

    return read, close, options.samplerate


def open_mic_reader(options: MusicOptions):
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
    device = _resolve_sd_input(sd, options.device_name)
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
