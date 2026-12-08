"""The MQTT connection: paho on its own network thread, the app behind the same
backend the Local API uses (it carries every call over to the Qt thread).

Qt-free. Whoever owns it calls ``update`` from the Qt thread with the app's
state; commands from Home Assistant arrive on paho's thread and go through the
backend. Retained messages keep Home Assistant right across restarts: the
light's description, its last state, and "offline" as LumaBLE's will when it
vanishes without saying goodbye.
"""

from __future__ import annotations

import json
import logging
import ssl
import threading
from collections.abc import Callable
from typing import Any

from app.mqtt.protocol import (
    OFFLINE,
    ONLINE,
    Command,
    discovery_payload,
    parse_command,
    state_payload,
    topics_for,
)

# Reported to the owner: (state, detail).
CONNECTING, CONNECTED, FAILED, STOPPED = "connecting", "connected", "failed", "stopped"
# The broker could not be reached at all (wrong address, down); paho keeps trying.
UNREACHABLE = "unreachable"
_log = logging.getLogger(__name__)
_QOS = 1
_KEEPALIVE_SECONDS = 60


def _default_client_factory(client_id: str):
    import paho.mqtt.client as mqtt

    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)


class MqttBridge:
    def __init__(
        self,
        backend: Any,
        config: dict[str, Any],
        password: str,
        *,
        sw_version: str,
        on_status: Callable[[str, str], None] = lambda _state, _detail: None,
        client_factory: Callable[[str], Any] = _default_client_factory,
    ) -> None:
        self._backend = backend
        self._config = config
        self._password = password
        self._sw_version = sw_version
        self._on_status = on_status
        self._client_factory = client_factory
        self._node = config["node_id"]
        self.topics = topics_for(self._node, config["discovery_prefix"])
        self._client = None
        self._lock = threading.Lock()
        self._connected = False
        self._effects: dict[str, int] = {}
        self._model = ""
        self._sent_discovery: str | None = None
        self._sent_state: str | None = None
        self._sent_strip: str | None = None

    # -- lifecycle (Qt thread) ---------------------------------------------

    def start(self) -> None:
        client = self._client_factory(f"{self._node}-app")
        if self._config["username"]:
            client.username_pw_set(self._config["username"], self._password or None)
        if self._config["tls"]:
            client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        client.will_set(self.topics.availability, OFFLINE, qos=_QOS, retain=True)
        client.on_connect = self._on_connect
        client.on_connect_fail = self._on_connect_fail
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=60)
        self._client = client
        self._on_status(CONNECTING, "")
        try:
            client.connect_async(self._config["host"], self._config["port"], keepalive=_KEEPALIVE_SECONDS)
            client.loop_start()
        except (OSError, ValueError) as exc:
            self._on_status(FAILED, str(exc))

    def stop(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        try:
            if self._connected:
                # Said, not left to the will: a deliberate stop is not a crash.
                client.publish(self.topics.availability, OFFLINE, qos=_QOS, retain=True).wait_for_publish(2.0)
            client.disconnect()
        except (OSError, RuntimeError, ValueError):
            pass
        client.loop_stop()
        self._connected = False
        self._on_status(STOPPED, "")

    # -- the app's state (Qt thread) ---------------------------------------

    def update(self, status: dict[str, Any], effects: dict[str, int], model: str) -> None:
        """Publish whatever changed: the description (effects, model), whether a
        strip is connected, and the light's state."""
        with self._lock:
            self._effects = dict(effects)
            self._model = model
            if not self._connected or self._client is None:
                return
            client = self._client
        names = {code: name for name, code in effects.items()}
        description = json.dumps(
            discovery_payload(self._node, self.topics, sw_version=self._sw_version, model=model, effects=list(effects)),
            ensure_ascii=False,
            sort_keys=True,
        )
        if description != self._sent_discovery:
            client.publish(self.topics.discovery, description, qos=_QOS, retain=True)
            self._sent_discovery = description
        strip = ONLINE if status.get("connected") else OFFLINE
        if strip != self._sent_strip:
            client.publish(self.topics.strip, strip, qos=_QOS, retain=True)
            self._sent_strip = strip
        state = json.dumps(state_payload(status, names), ensure_ascii=False, sort_keys=True)
        if state != self._sent_state:
            client.publish(self.topics.state, state, qos=_QOS, retain=True)
            self._sent_state = state

    # -- paho's thread -----------------------------------------------------

    def _on_connect(self, client, _userdata, _flags, reason_code, _properties=None) -> None:
        if getattr(reason_code, "is_failure", False):
            self._on_status(FAILED, str(reason_code))
            return
        with self._lock:
            self._connected = True
            # A fresh session: say everything again on the next update.
            self._sent_discovery = self._sent_state = self._sent_strip = None
        client.publish(self.topics.availability, ONLINE, qos=_QOS, retain=True)
        client.subscribe(self.topics.command, qos=_QOS)
        self._on_status(CONNECTED, "")

    def _on_connect_fail(self, _client, _userdata) -> None:
        if self._client is not None:
            self._on_status(UNREACHABLE, "")

    def _on_disconnect(self, _client, _userdata, _flags, reason_code, _properties=None) -> None:
        with self._lock:
            self._connected = False
        if self._client is not None:  # not our own stop: paho reconnects by itself
            self._on_status(CONNECTING, str(reason_code))

    def _on_message(self, _client, _userdata, message) -> None:
        if message.topic != self.topics.command:
            return
        with self._lock:
            effects = dict(self._effects)
        command = parse_command(bytes(message.payload), effects)
        if command is None:
            return
        try:
            self._apply(command)
        except Exception:
            # Busy, closing, or a command the app turned down. Raised here it
            # would end paho's network thread, and with it the whole bridge;
            # Home Assistant sees the old state come back instead.
            _log.debug("MQTT command not applied", exc_info=True)

    def _apply(self, command: Command) -> None:
        backend = self._backend
        if command.power is False:
            backend.set_power(False, None)
            return
        wants_light = command.rgb is not None or command.effect_code is not None or command.brightness is not None
        if command.power is True and not backend.status().get("power"):
            backend.set_power(True, None)
        elif command.power is True and not wants_light:
            backend.set_power(True, None)
        if command.effect_code is not None:
            backend.set_effect(command.effect_code, None, None)
        elif command.rgb is not None:
            backend.set_color(*command.rgb, None)
        if command.brightness is not None:
            backend.set_brightness(command.brightness, None)
