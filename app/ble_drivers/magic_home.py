from __future__ import annotations

from app.ble_drivers import lednet_classic
from app.ble_drivers.base import EffectPreset, LedBleDriver, clamp, packet

MAGIC_HOME_SERVICE_UUID = "0000ffe5-0000-1000-8000-00805f9b34fb"
MAGIC_HOME_WRITE_UUID = "0000ffe9-0000-1000-8000-00805f9b34fb"
TRIONES_CONFLICT_NAME_TOKENS = (
    "triones",
    "happy lighting",
    "happylighting",
    "ledble",
    "led blue",
    "ledblue",
    "zengge",
    "magic blue",
)

# Zengge's newer LEDnetWF controllers carry "LEDnet" in their name but speak
# another protocol entirely (see known_signatures); these commands are not theirs.
LEDNETWF_NAME_TOKENS = ("lednetwf", "iotwf")


def build_power_command(enabled: bool) -> bytes:
    return packet(0xCC, 0x23 if enabled else 0x24, 0x33)


def build_color_command(red: int, green: int, blue: int) -> bytes:
    return packet(0x56, clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255), 0x00, 0xF0, 0xAA)


# Until 0.4.6 this sent bb 00 01 <effect> 44: the effect where the protocol
# wants it last, so the controller read effect 0 and ignored it. The command is
# bb <effect> <delay> 44, as for Triones (see lednet_classic).
DEFAULT_EFFECT_SPEED = 50


def build_effect_command(code: int, speed_percent: int = DEFAULT_EFFECT_SPEED) -> bytes:
    command = lednet_classic.effect_command(clamp(code, 0x25, 0x38), speed_percent)
    assert command is not None
    return command


MAGIC_HOME_EFFECTS: tuple[EffectPreset, ...] = (
    EffectPreset("static_color", 0),
    EffectPreset("magic_home_rainbow", 0x25),
    *(EffectPreset(f"magic_home_effect_{code:02x}", code) for code in range(0x26, 0x39)),
)


class MagicHomeDriver(lednet_classic.LednetClassicState, LedBleDriver):
    id = "magic_home"
    brightness_via_rgb = True
    display_name = "Magic Home BLE"
    transport = "BLE"
    protocol_notes = (
        "Bluetooth Magic Home-compatible controller; not the Wi-Fi Magic Home protocol, and not LEDnetWF."
    )
    name_tokens = (
        "magic home",
        "magichome",
        "magic_home",
        "magic light",
        "magiclight",
        "lednet",
    )
    scan_service_uuids = frozenset({MAGIC_HOME_SERVICE_UUID})
    known_write_uuids = frozenset({MAGIC_HOME_WRITE_UUID})
    interesting_service_uuids = frozenset({MAGIC_HOME_SERVICE_UUID})
    effects = MAGIC_HOME_EFFECTS

    def __init__(self) -> None:
        self._last_brightness_percent = 100
        self.reset_runtime_state()

    def reset_runtime_state(self) -> None:
        self._last_brightness_percent = 100
        self.reset_lednet_state()

    def remember_brightness(self, value_percent: int) -> None:
        self._last_brightness_percent = clamp(value_percent, 0, 100)

    def matches_scan(self, name: str, service_uuids) -> bool:
        lowered_name = (name or "").lower()
        if any(token in lowered_name for token in TRIONES_CONFLICT_NAME_TOKENS + LEDNETWF_NAME_TOKENS):
            return False
        # FFE5 is shared by some Triones-family devices. During scan we only
        # claim Magic Home when the advertisement name is explicit; connected
        # service discovery can still validate FFE5 + FFE9 more safely later.
        return any(token in lowered_name for token in self.name_tokens)

    def matches_services(self, name: str, services) -> bool:
        lowered_name = (name or "").lower()
        if any(token in lowered_name for token in TRIONES_CONFLICT_NAME_TOKENS + LEDNETWF_NAME_TOKENS):
            return False

        service_uuid_set = {str(service.uuid).lower() for service in services}
        characteristic_uuid_set = {
            str(characteristic.uuid).lower()
            for service in services
            for characteristic in service.characteristics
        }
        if MAGIC_HOME_SERVICE_UUID in service_uuid_set and MAGIC_HOME_WRITE_UUID in characteristic_uuid_set:
            return True
        return super().matches_services(name, services)

    def power_payloads(self, enabled: bool) -> list[bytes]:
        return [build_power_command(enabled)]

    def color_payloads(self, red: int, green: int, blue: int) -> list[bytes]:
        factor = self._last_brightness_percent / 100
        rgb = (
            round(clamp(red, 0, 255) * factor),
            round(clamp(green, 0, 255) * factor),
            round(clamp(blue, 0, 255) * factor),
        )
        return [self._with_white(rgb, build_color_command(*rgb))]

    def brightness_payloads(self, value_percent: int) -> list[bytes]:
        self.remember_brightness(value_percent)
        return []

    def effect_payload(self, code: int) -> bytes | None:
        code = int(code)
        if not 0x25 <= code <= 0x38:
            return None
        return build_effect_command(code)

    def effect_payload_with_speed(self, code: int, value_percent: int) -> bytes | None:
        return lednet_classic.effect_command(int(code), value_percent)

    def supports_effect_speed(self) -> bool:
        return True
