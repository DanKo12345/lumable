"""What LumaBLE says over MQTT, and what it understands. Pure: no Qt, no network.

The strip appears in Home Assistant by MQTT discovery as one light using HA's
JSON schema (https://www.home-assistant.io/integrations/light.mqtt/):

  <prefix>/light/<node>/light/config   the light's description (retained)
  lumable/<node>/availability          "online" / "offline": LumaBLE itself (its will)
  lumable/<node>/strip                 "online" / "offline": a strip is connected
  lumable/<node>/light/state           {"state", "brightness", "color_mode", "color", "effect"}
  lumable/<node>/light/set             the same keys, from Home Assistant

Brightness is in percent both ways (brightness_scale 100), as in the app.
"""

from __future__ import annotations

import json
import math
import re
import secrets
from dataclasses import dataclass
from typing import Any

DEFAULT_PORT = 1883
DEFAULT_TLS_PORT = 8883
DEFAULT_DISCOVERY_PREFIX = "homeassistant"
BASE_TOPIC = "lumable"
ONLINE, OFFLINE = "online", "offline"
_TOPIC_PART = re.compile(r"[a-z0-9_-]{1,64}")
_MAX_COMMAND_BYTES = 4096


def new_node_id() -> str:
    """This installation's name on the broker, made once and kept."""
    return "lumable_" + secrets.token_hex(4)


def validate_mqtt_settings(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        data = {}
    tls = bool(data.get("tls", False))
    try:
        port = int(data.get("port", DEFAULT_TLS_PORT if tls else DEFAULT_PORT))
    except (TypeError, ValueError):
        port = DEFAULT_TLS_PORT if tls else DEFAULT_PORT
    if not 1 <= port <= 65535:
        port = DEFAULT_TLS_PORT if tls else DEFAULT_PORT
    node_id = str(data.get("node_id", "") or "").strip().lower()
    prefix = str(data.get("discovery_prefix", "") or "").strip().strip("/") or DEFAULT_DISCOVERY_PREFIX
    return {
        "enabled": bool(data.get("enabled", False)),
        "host": str(data.get("host", "") or "").strip()[:253],
        "port": port,
        "username": str(data.get("username", "") or "").strip()[:128],
        # Encrypted for this Windows user (app/secret_store.py), never plain.
        "password": str(data.get("password", "") or "") if str(data.get("password", "")).startswith("dpapi:") else "",
        "tls": tls,
        "discovery_prefix": prefix if "#" not in prefix and "+" not in prefix else DEFAULT_DISCOVERY_PREFIX,
        "node_id": node_id if _TOPIC_PART.fullmatch(node_id) else "",
    }


@dataclass(frozen=True, slots=True)
class Topics:
    availability: str
    strip: str
    state: str
    command: str
    discovery: str


def topics_for(node_id: str, discovery_prefix: str = DEFAULT_DISCOVERY_PREFIX) -> Topics:
    base = f"{BASE_TOPIC}/{node_id}"
    return Topics(
        availability=f"{base}/availability",
        strip=f"{base}/strip",
        state=f"{base}/light/state",
        command=f"{base}/light/set",
        discovery=f"{discovery_prefix}/light/{node_id}/light/config",
    )


def discovery_payload(
    node_id: str,
    topics: Topics,
    *,
    sw_version: str,
    model: str,
    effects: list[str],
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": None,  # the light is the device: HA shows the device's name
        "unique_id": f"{node_id}_light",
        "schema": "json",
        "state_topic": topics.state,
        "command_topic": topics.command,
        "availability": [{"topic": topics.availability}, {"topic": topics.strip}],
        "availability_mode": "all",
        "brightness": True,
        "brightness_scale": 100,
        "supported_color_modes": ["rgb"],
        "device": {
            "identifiers": [node_id],
            "name": "LumaBLE",
            "manufacturer": "LumaBLE",
            "model": model or "LED strip",
            "sw_version": sw_version,
        },
    }
    if effects:
        payload["effect"] = True
        payload["effect_list"] = list(effects)
    return payload


def state_payload(status: dict[str, Any], effect_names: dict[int, str]) -> dict[str, Any]:
    color = status.get("color") or {}
    effect = status.get("effect") or {}
    code = effect.get("ref") if isinstance(effect, dict) else None
    return {
        "state": "ON" if status.get("power") else "OFF",
        "brightness": max(0, min(100, int(status.get("brightness", 0) or 0))),
        "color_mode": "rgb",
        "color": {channel: max(0, min(255, int(color.get(channel, 0) or 0))) for channel in ("r", "g", "b")},
        "effect": effect_names.get(int(code)) if isinstance(code, int) else None,
    }


@dataclass(frozen=True, slots=True)
class Command:
    power: bool | None = None
    brightness: int | None = None
    rgb: tuple[int, int, int] | None = None
    effect_code: int | None = None


def _number(value: Any, highest: int) -> int | None:
    # JSON allows NaN and Infinity; neither is a brightness or a colour.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return max(0, min(highest, round(value)))


def parse_command(payload: bytes, effect_codes: dict[str, int]) -> Command | None:
    """A command from Home Assistant, or None if it is not one we can trust."""
    if len(payload) > _MAX_COMMAND_BYTES:
        return None
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    state = str(data.get("state", "")).upper()
    power = {"ON": True, "OFF": False}.get(state)
    brightness = _number(data.get("brightness"), 100)
    rgb = None
    color = data.get("color")
    if isinstance(color, dict):
        channels = tuple(_number(color.get(name), 255) for name in ("r", "g", "b"))
        if None not in channels:
            rgb = channels  # type: ignore[assignment]
    effect_code = effect_codes.get(str(data.get("effect"))) if "effect" in data else None
    command = Command(power=power, brightness=brightness, rgb=rgb, effect_code=effect_code)
    return None if command == Command() else command
