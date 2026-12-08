"""The original LEDnet protocol, spoken by Triones / Happy Lighting and by Magic
Home's Bluetooth controllers alike: reading the state back.

From the protocol as published by led-ble (Apache-2.0) and documented in
flux_led; see THIRD_PARTY_NOTICES. Not verified on a strip by LumaBLE.

  ask:     ef 01 77
  answer:  66 <model> <23 on | 24 off> <pattern> <mode> <speed> r g b <white> <version> 99

``pattern`` is 0x41 or 0x61 while the strip shows a plain colour and 0x25-0x38
while it runs one of its built-in effects, the same codes the effect command
takes. Brightness is not reported: these controllers have none of their own, so
the colour comes back already dimmed.
"""

from __future__ import annotations

from dataclasses import replace

from app.ble_drivers.base import DeviceState, packet

STATE_QUERY = packet(0xEF, 0x01, 0x77)
# Triones answer on FFD4, Magic Home on FFE4.
NOTIFY_UUIDS = (
    "0000ffd4-0000-1000-8000-00805f9b34fb",
    "0000ffe4-0000-1000-8000-00805f9b34fb",
)
# Controllers that answer are asked again while the link is idle, so a change
# made with the remote shows up in the app.
POLL_SECONDS = 10.0

_ANSWER_LENGTH = 11
_STATIC_PATTERNS = frozenset({0x41, 0x61})
_FIRST_EFFECT, _LAST_EFFECT = 0x25, 0x38


def read_state(frame: bytes, state: DeviceState) -> DeviceState | None:
    frame = bytes(frame)
    if len(frame) < _ANSWER_LENGTH or frame[0] != 0x66:
        return None
    power = {0x23: True, 0x24: False}.get(frame[2])
    if power is None:
        return None
    pattern = frame[3]
    if pattern in _STATIC_PATTERNS:
        effect: int | None = 0
    elif _FIRST_EFFECT <= pattern <= _LAST_EFFECT:
        effect = pattern
    else:
        effect = None  # music, a custom programme, or something unnamed
    return replace(state, power=power, effect_code=effect, rgb=(frame[6], frame[7], frame[8]), white=frame[9])


# A white LED. The model number in the answer says whether there is one: the
# models led-ble knows all have it, 0x04 alongside the colour (RGBW), the others
# instead of it (RGB/W). A model it does not know counts only if its answer
# carries some white. Set with  56 r g b <white> <mode> aa, where the mode is
# f0 colour only (what LumaBLE always sent), 0f white only, 00 both.
WHITE_ALONGSIDE, WHITE_INSTEAD = "alongside", "instead"
_WHITE_MODELS = {0x04: WHITE_ALONGSIDE, 0x10: WHITE_INSTEAD, 0x15: WHITE_INSTEAD, 0x54: WHITE_INSTEAD,
                 0xE3: WHITE_INSTEAD}
_WRITE_COLOUR, _WRITE_WHITE, _WRITE_BOTH = 0xF0, 0x0F, 0x00


def white_kind(frame: bytes) -> str | None:
    """How the answering controller has its white LED, or None for none."""
    frame = bytes(frame)
    if len(frame) < _ANSWER_LENGTH or frame[0] != 0x66:
        return None
    if frame[1] in _WHITE_MODELS:
        return _WHITE_MODELS[frame[1]]
    return WHITE_INSTEAD if frame[9] else None


def white_command(white: int, kind: str, rgb: tuple[int, int, int] = (0, 0, 0)) -> bytes:
    white = max(0, min(255, int(white)))
    if kind == WHITE_ALONGSIDE:
        return packet(0x56, *rgb, white, _WRITE_BOTH, 0xAA)
    return packet(0x56, 0, 0, 0, white, _WRITE_WHITE, 0xAA)


# Effects: bb <effect> <delay> 44, the delay 1 (fastest) to 31 (slowest).
FIRST_EFFECT_CODE, LAST_EFFECT_CODE = 0x25, 0x38
_FASTEST_DELAY, _SLOWEST_DELAY = 1, 31


def effect_delay(speed_percent: int) -> int:
    """The delay byte for a speed of 0 (slowest) to 100 (fastest)."""
    speed = max(0, min(100, int(speed_percent)))
    return _SLOWEST_DELAY - round(speed / 100 * (_SLOWEST_DELAY - _FASTEST_DELAY))


def effect_command(code: int, speed_percent: int) -> bytes | None:
    if not FIRST_EFFECT_CODE <= int(code) <= LAST_EFFECT_CODE:
        return None
    return packet(0xBB, int(code), effect_delay(speed_percent), 0x44)


def dimmed(rgb: tuple[int, int, int], brightness_percent: int) -> tuple[int, int, int]:
    """The colour these drivers write for ``rgb`` at ``brightness_percent``."""
    factor = max(0, min(100, int(brightness_percent))) / 100
    return tuple(round(max(0, min(255, int(channel))) * factor) for channel in rgb)  # type: ignore[return-value]


class LednetClassicState:
    """Reading back and the white LED, shared by the drivers that speak this
    protocol (Triones, Magic Home). They keep ``_last_brightness_percent``."""

    _last_brightness_percent: int

    # Asked again while the link is idle, but only once the controller has
    # answered at all.
    state_notify_uuids = NOTIFY_UUIDS
    keepalive_interval_seconds = POLL_SECONDS

    def reset_lednet_state(self) -> None:
        self._answers_state = False
        self._white_kind: str | None = None
        self._white_percent = 0
        self._shown_rgb = (0, 0, 0)

    def state_query_payloads(self) -> list[bytes]:
        return [STATE_QUERY]

    def keepalive_payload(self) -> bytes | None:
        return STATE_QUERY if self._answers_state else None

    def read_state(self, frame: bytes, state: DeviceState) -> DeviceState | None:
        result = read_state(frame, state)
        if result is None:
            return None
        self._answers_state = True
        self._white_kind = white_kind(frame) or self._white_kind
        if self._white_kind == WHITE_INSTEAD and result.white and result.rgb == (0, 0, 0):
            # Showing its white, so there is no colour to speak of.
            result = replace(result, rgb=None)
        if self._white_kind is None:
            result = replace(result, white=None)
        return result

    def has_white_channel(self) -> bool:
        return self._white_kind is not None

    def white_mixes_with_color(self) -> bool:
        return self._white_kind == WHITE_ALONGSIDE

    def _white_byte(self) -> int:
        return round(self._white_percent * 255 / 100 * self._last_brightness_percent / 100)

    def white_payloads(self, level_percent: int) -> list[bytes]:
        if self._white_kind is None:
            return []
        self._white_percent = max(0, min(100, int(level_percent)))
        rgb = self._shown_rgb if self._white_kind == WHITE_ALONGSIDE else (0, 0, 0)
        return [white_command(self._white_byte(), self._white_kind, rgb)]

    def _with_white(self, rgb: tuple[int, int, int], plain: bytes) -> bytes:
        """The colour command; with the white LED kept on beside it where it can be."""
        self._shown_rgb = rgb
        if self._white_kind != WHITE_ALONGSIDE or not self._white_percent:
            if self._white_kind == WHITE_INSTEAD:
                self._white_percent = 0  # a colour ends the white
            return plain
        return white_command(self._white_byte(), self._white_kind, rgb)

    def shown_color(self, rgb: tuple[int, int, int]) -> tuple[int, int, int]:
        return dimmed(rgb, self._last_brightness_percent)
