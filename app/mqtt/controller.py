"""Owns the MQTT bridge's lifecycle and its settings card.

Runs only when the person has turned it on, named a broker, and has Pro. The
app's state goes out about once a second, and only when it changed; Home
Assistant's commands come in through the Local API's backend.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from app import secret_store
from app.app_info import APP_VERSION
from app.feature_gate import can_use
from app.localization import localization_manager
from app.mqtt.bridge import CONNECTED, CONNECTING, FAILED, UNREACHABLE, MqttBridge
from app.mqtt.protocol import DEFAULT_PORT, DEFAULT_TLS_PORT, new_node_id, validate_mqtt_settings
from app.storage import save_settings

FEATURE = "mqtt"
_PUBLISH_MS = 1000


class MqttController(QObject):
    # From paho's thread to this one.
    _bridge_status = Signal(str, str)

    def __init__(self, host: Any, backend: Callable[[], Any], *, bridge_factory=MqttBridge) -> None:
        super().__init__(host)
        self._host = host
        self._backend = backend
        self._bridge_factory = bridge_factory
        self._bridge: MqttBridge | None = None
        self._state = "off"
        self._detail = ""
        self._timer: QTimer | None = None
        self._bridge_status.connect(self._on_bridge_status, Qt.QueuedConnection)

    # -- settings ------------------------------------------------------------

    def config(self) -> dict[str, Any]:
        raw = self._host._settings.get("mqtt", {}) if isinstance(self._host._settings, dict) else {}
        return validate_mqtt_settings(raw)

    def _persist(self, config: dict[str, Any]) -> None:
        if isinstance(self._host._settings, dict):
            self._host._settings["mqtt"] = validate_mqtt_settings(config)
            save_settings(self._host._settings)

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        self.apply_settings()

    def shutdown(self) -> None:
        self.stop()

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        bridge, self._bridge = self._bridge, None
        if bridge is not None:
            bridge.stop()

    def is_running(self) -> bool:
        return self._bridge is not None

    def apply_settings(self) -> None:
        self.stop()
        config = self.config()
        if not config["node_id"]:
            config["node_id"] = new_node_id()
            self._persist(config)
        if not config["enabled"]:
            self._set_state("off")
        elif not can_use(FEATURE):
            self._set_state("locked")
        elif not config["host"]:
            self._set_state("needs_host")
        else:
            self._bridge = self._bridge_factory(
                self._backend(),
                config,
                secret_store.reveal(config["password"]),
                sw_version=APP_VERSION,
                on_status=self._bridge_status.emit,
            )
            self._bridge.start()
            if self._timer is None:
                self._timer = QTimer(self)
                self._timer.setInterval(_PUBLISH_MS)
                self._timer.timeout.connect(self.publish)
            self._timer.start()
        self.refresh()

    def publish(self) -> None:
        """Hand the bridge the app's state; it sends only what changed."""
        if self._bridge is None:
            return
        try:
            status = self._backend().status()
        except (TimeoutError, RuntimeError):
            return
        ble = self._host._ble
        driver = getattr(ble, "_driver", None)
        self._bridge.update(status, self.effects(), str(getattr(driver, "display_name", "") or ""))

    def effects(self) -> dict[str, int]:
        """The connected strip's effects by the names the app shows, code 0 (a
        plain colour) left out. A name used twice gets its code added."""
        effects: dict[str, int] = {}
        for preset in self._host._ble.effect_presets() if self._host._is_connected else ():
            if preset.code == 0:
                continue
            name = localization_manager.effect_name(preset.key)
            effects[name if name not in effects else f"{name} ({preset.code:#04x})"] = preset.code
        return effects

    def _on_bridge_status(self, state: str, detail: str) -> None:
        if self._bridge is None and state != "stopped":
            return
        self._set_state(state, detail)
        if state == CONNECTED:
            self.publish()
        self.refresh()

    def _set_state(self, state: str, detail: str = "") -> None:
        self._state, self._detail = state, detail

    def state(self) -> str:
        return self._state

    # -- the card ------------------------------------------------------------

    def wire(self) -> None:
        host = self._host
        host.mqtt_enable_button.clicked.connect(self._on_toggle_enabled)
        host.mqtt_host_field.editingFinished.connect(self._on_fields_changed)
        host.mqtt_port_field.editingFinished.connect(self._on_fields_changed)
        host.mqtt_user_field.editingFinished.connect(self._on_fields_changed)
        host.mqtt_password_field.editingFinished.connect(self._on_password_entered)
        host.mqtt_forget_password_button.clicked.connect(self._forget_password)
        host.mqtt_tls_button.clicked.connect(self._on_tls_toggled)
        self.refresh()

    def _on_toggle_enabled(self) -> None:
        host = self._host
        wanted = host.mqtt_enable_button.isChecked()
        if wanted and not can_use(FEATURE):
            host.mqtt_enable_button.setChecked(False)
            host._show_license_overlay()
            return
        config = self.config()
        config["enabled"] = wanted
        self._persist(config)
        self.apply_settings()

    def _on_fields_changed(self) -> None:
        host = self._host
        config = self.config()
        changed = dict(config)
        changed["host"] = host.mqtt_host_field.text()
        changed["port"] = host.mqtt_port_field.text()
        changed["username"] = host.mqtt_user_field.text()
        changed = validate_mqtt_settings(changed)
        if changed == config:
            return
        self._persist(changed)
        self.apply_settings()

    def _on_tls_toggled(self) -> None:
        config = self.config()
        config["tls"] = self._host.mqtt_tls_button.isChecked()
        # Moving to or from TLS takes the usual port along, unless one was chosen.
        if config["port"] in (DEFAULT_PORT, DEFAULT_TLS_PORT):
            config["port"] = DEFAULT_TLS_PORT if config["tls"] else DEFAULT_PORT
        self._persist(config)
        self.apply_settings()

    def _on_password_entered(self) -> None:
        field = self._host.mqtt_password_field
        typed = field.text()
        if not typed:
            return
        field.clear()
        config = self.config()
        config["password"] = secret_store.protect(typed)
        self._persist(config)
        self.apply_settings()

    def _forget_password(self) -> None:
        config = self.config()
        if not config["password"]:
            return
        config["password"] = ""
        self._persist(config)
        self.apply_settings()

    def refresh(self) -> None:
        host = self._host
        if not hasattr(host, "mqtt_enable_button"):
            return
        config = self.config()
        tr = host._tr
        host.mqtt_enable_button.setChecked(config["enabled"] and can_use(FEATURE))
        host.mqtt_enable_button.setText(tr("mqtt.on_button" if host.mqtt_enable_button.isChecked() else "mqtt.off_button"))
        for field, value in (
            (host.mqtt_host_field, config["host"]),
            (host.mqtt_port_field, str(config["port"])),
            (host.mqtt_user_field, config["username"]),
        ):
            if not field.hasFocus() and field.text() != value:
                field.setText(value)
        host.mqtt_tls_button.setChecked(config["tls"])
        stored = bool(config["password"])
        host.mqtt_password_field.setPlaceholderText(tr("mqtt.password_saved" if stored else "mqtt.password_placeholder"))
        host.mqtt_forget_password_button.setVisible(stored)
        address = f"{config['host']}:{config['port']}"
        text = {
            "off": tr("mqtt.status_off"),
            "locked": tr("mqtt.status_locked"),
            "needs_host": tr("mqtt.status_needs_host"),
            CONNECTING: tr("mqtt.status_connecting", address=address),
            CONNECTED: tr("mqtt.status_connected", address=address),
            FAILED: tr("mqtt.status_failed", address=address, error=self._detail or "?"),
            UNREACHABLE: tr("mqtt.status_unreachable", address=address),
            "stopped": tr("mqtt.status_off"),
        }.get(self._state, tr("mqtt.status_off"))
        host.mqtt_status_label.setText(text)
        if hasattr(host, "settings_panel"):
            host.settings_panel.sync_mqtt(configured=bool(config["host"]))

    def relocalize(self) -> None:
        host = self._host
        if not hasattr(host, "mqtt_card"):
            return
        tr = host._tr
        host.mqtt_card.title_label.setText(tr("mqtt.title"))
        if host.mqtt_card.subtitle_label is not None:
            host.mqtt_card.subtitle_label.setText(tr("mqtt.subtitle"))
        host.mqtt_host_label.setText(tr("mqtt.host"))
        host.mqtt_port_label.setText(tr("mqtt.port"))
        host.mqtt_user_label.setText(tr("mqtt.username"))
        host.mqtt_password_label.setText(tr("mqtt.password"))
        host.mqtt_tls_button.setText(tr("mqtt.tls"))
        host.mqtt_forget_password_button.setText(tr("mqtt.forget_password"))
        host.mqtt_host_field.setPlaceholderText(tr("mqtt.host_placeholder"))
        host.mqtt_note.setText(tr("mqtt.note"))
        self.refresh()
