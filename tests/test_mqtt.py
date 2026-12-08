"""The strip in Home Assistant over MQTT: discovery, state, commands, and a
password that never sits in the settings file as text.

The last tests run the real paho client against a small MQTT 3.1.1 broker
written here, so the library's callbacks and the bytes on the wire are checked,
not just a stand-in for them.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app import secret_store
from app.backup import build_backup
from app.mqtt.bridge import CONNECTED, MqttBridge
from app.mqtt.protocol import (
    Command,
    discovery_payload,
    parse_command,
    state_payload,
    topics_for,
    validate_mqtt_settings,
)

NODE = "lumable_abcd1234"
TOPICS = topics_for(NODE)
STATUS = {"connected": True, "power": True, "brightness": 40, "color": {"r": 0, "g": 255, "b": 0}, "effect": None}


def _config(**changes):
    config = validate_mqtt_settings({"enabled": True, "host": "127.0.0.1", "node_id": NODE})
    config.update(changes)
    return config


# -- What goes on the wire ---------------------------------------------------


def test_settings_are_cleaned_and_a_plain_password_is_never_kept():
    clean = validate_mqtt_settings({"port": "99999", "password": "hunter2", "node_id": "Bad Id!", "discovery_prefix": "ha/#"})
    assert clean["port"] == 1883 and clean["password"] == "" and clean["node_id"] == ""
    assert clean["discovery_prefix"] == "homeassistant"
    assert validate_mqtt_settings({"tls": True})["port"] == 8883
    sealed = secret_store.protect("hunter2")
    assert validate_mqtt_settings({"password": sealed})["password"] == sealed


def test_the_light_describes_itself_for_home_assistant_discovery():
    payload = discovery_payload(NODE, TOPICS, sw_version="0.4.6", model="Govee H617A", effects=["Forest", "Aurora"])
    assert TOPICS.discovery == f"homeassistant/light/{NODE}/light/config"
    assert payload["schema"] == "json" and payload["unique_id"] == f"{NODE}_light"
    assert payload["command_topic"] == TOPICS.command and payload["state_topic"] == TOPICS.state
    assert payload["brightness"] is True and payload["brightness_scale"] == 100
    assert payload["supported_color_modes"] == ["rgb"]
    # Unavailable when LumaBLE is gone or no strip is connected.
    assert payload["availability"] == [{"topic": TOPICS.availability}, {"topic": TOPICS.strip}]
    assert payload["availability_mode"] == "all"
    assert payload["effect_list"] == ["Forest", "Aurora"]
    assert payload["device"]["identifiers"] == [NODE] and payload["device"]["model"] == "Govee H617A"
    assert "effect" not in discovery_payload(NODE, TOPICS, sw_version="x", model="", effects=[])


def test_the_state_says_what_the_app_shows():
    state = state_payload({**STATUS, "effect": {"kind": "firmware", "ref": 0xC2}}, {0xC2: "Forest"})
    assert state == {"state": "ON", "brightness": 40, "color_mode": "rgb", "color": {"r": 0, "g": 255, "b": 0},
                     "effect": "Forest"}
    off = state_payload({"power": False, "brightness": 250, "color": {"r": 999}}, {})
    assert off["state"] == "OFF" and off["brightness"] == 100 and off["color"] == {"r": 255, "g": 0, "b": 0}
    assert off["effect"] is None


def test_commands_from_home_assistant_are_read_carefully():
    effects = {"Forest": 0xC2}
    assert parse_command(b'{"state":"ON","color":{"r":1,"g":2,"b":3},"brightness":55}', effects) == Command(
        power=True, brightness=55, rgb=(1, 2, 3))
    assert parse_command(b'{"state":"OFF"}', effects) == Command(power=False)
    assert parse_command(b'{"state":"ON","effect":"Forest"}', effects) == Command(power=True, effect_code=0xC2)
    assert parse_command(b'{"effect":"Nope"}', effects) is None
    assert parse_command(b'{"brightness":true}', effects) is None
    assert parse_command(b'{"color":{"r":1,"g":2}}', effects) is None
    for junk in (b"ON", b"[1,2]", b"\xff\xfe"):
        assert parse_command(junk, effects) is None
    # JSON allows NaN and Infinity; neither is a number of anything.
    assert parse_command(b'{"state":"ON","brightness":NaN}', effects) == Command(power=True)
    assert parse_command(b'{"brightness":Infinity}', effects) is None
    assert parse_command(b'{"color":{"r":NaN,"g":2,"b":3}}', effects) is None
    # A real command, but far longer than any Home Assistant sends: not read at all.
    assert parse_command(json.dumps({"state": "OFF", "pad": "x" * 5000}).encode(), effects) is None


def test_the_password_is_stored_encrypted_for_this_user_only():
    sealed = secret_store.protect("пароль от брокера")
    assert sealed.startswith("dpapi:") and "пароль" not in sealed
    assert secret_store.reveal(sealed) == "пароль от брокера"
    assert secret_store.protect("") == ""
    for broken in ("", "hunter2", "dpapi:", "dpapi:!!!", "dpapi:" + "A" * 40):
        assert secret_store.reveal(broken) == ""


def test_the_settings_survive_a_restart(tmp_path, monkeypatch):
    from app import storage

    monkeypatch.setattr(storage, "SETTINGS_PATH", tmp_path / "settings.json")
    sealed = secret_store.protect("x")
    settings = storage.validate_settings({})
    settings["mqtt"] = {"enabled": True, "host": "10.0.0.2", "port": 8883, "tls": True, "password": sealed,
                        "node_id": NODE}
    storage.save_settings(settings)
    kept = storage.validate_settings(json.loads((tmp_path / "settings.json").read_text(encoding="utf-8")))["mqtt"]
    assert kept["enabled"] and kept["host"] == "10.0.0.2" and kept["port"] == 8883 and kept["tls"]
    assert kept["password"] == sealed and kept["node_id"] == NODE
    assert storage.validate_settings({"mqtt": {"password": "plain"}})["mqtt"]["password"] == ""


def test_a_backup_never_carries_the_broker_or_its_password():
    settings = {"scenes": [], "automations": [], "mqtt": {"host": "10.0.0.2", "password": secret_store.protect("x")}}
    assert "mqtt" not in json.dumps(build_backup(settings)["data"])


# -- The bridge, with a stand-in client ------------------------------------


class _Client:
    def __init__(self):
        self.calls = []
        self.published = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, args, kwargs))

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload, retain))
        return SimpleNamespace(wait_for_publish=lambda _timeout=None: None)


def _bridge(config=None, backend=None):
    client = _Client()
    statuses = []
    bridge = MqttBridge(backend or MagicMock(), config or _config(username="ha", tls=True), "secret",
                        sw_version="0.4.6", on_status=lambda *s: statuses.append(s), client_factory=lambda _id: client)
    return bridge, client, statuses


def test_starting_leaves_a_will_and_signs_in():
    bridge, client, statuses = _bridge()
    bridge.start()
    names = {name: (args, kwargs) for name, args, kwargs in client.calls}
    assert names["will_set"] == ((TOPICS.availability, "offline"), {"qos": 1, "retain": True})
    assert names["username_pw_set"][0] == ("ha", "secret")
    assert "tls_set" in names
    assert names["connect_async"][0] == ("127.0.0.1", 1883)
    assert statuses[-1][0] == "connecting"


def test_once_connected_it_says_online_listens_and_publishes_only_changes():
    bridge, client, statuses = _bridge()
    bridge.start()
    bridge._on_connect(client, None, None, SimpleNamespace(is_failure=False))
    assert (TOPICS.availability, "online", True) in client.published
    assert ("subscribe", (TOPICS.command,), {"qos": 1}) in client.calls
    assert statuses[-1][0] == CONNECTED
    client.published.clear()
    bridge.update(STATUS, {"Forest": 0xC2}, "Govee H617A")
    topics = [topic for topic, _payload, retain in client.published if retain]
    assert topics == [TOPICS.discovery, TOPICS.strip, TOPICS.state]
    client.published.clear()
    bridge.update(STATUS, {"Forest": 0xC2}, "Govee H617A")
    assert client.published == []
    bridge.update({**STATUS, "brightness": 41}, {"Forest": 0xC2}, "Govee H617A")
    assert [topic for topic, _p, _r in client.published] == [TOPICS.state]
    # After a reconnect everything is said again.
    bridge._on_connect(client, None, None, SimpleNamespace(is_failure=False))
    client.published.clear()
    bridge.update({**STATUS, "brightness": 41}, {"Forest": 0xC2}, "Govee H617A")
    assert len(client.published) == 3


def test_a_refused_login_is_reported_not_treated_as_connected():
    bridge, client, statuses = _bridge()
    bridge.start()
    bridge._on_connect(client, None, None, SimpleNamespace(is_failure=True, __str__=lambda self: "Not authorized"))
    assert statuses[-1][0] == "failed"
    bridge.update(STATUS, {}, "")
    assert client.published == []


def test_a_broker_that_cannot_be_reached_is_said_so():
    bridge, client, statuses = _bridge()
    bridge.start()
    client.on_connect_fail(client, None)
    assert statuses[-1] == ("unreachable", "")


def _command(bridge, client, payload):
    bridge._on_message(client, None, SimpleNamespace(topic=TOPICS.command, payload=payload))


def test_commands_reach_the_app_in_the_right_order():
    backend = MagicMock()
    backend.status.return_value = {"power": False}
    bridge, client, _ = _bridge(backend=backend)
    bridge.start()
    bridge.update(STATUS, {"Forest": 0xC2}, "")
    _command(bridge, client, b'{"state":"ON","color":{"r":1,"g":2,"b":3},"brightness":50}')
    assert [c[0] for c in backend.method_calls if c[0] != "status"] == ["set_power", "set_color", "set_brightness"]
    assert backend.set_power.call_args.args == (True, None)
    assert backend.set_color.call_args.args == (1, 2, 3, None)
    backend.reset_mock()
    backend.status.return_value = {"power": True}
    _command(bridge, client, b'{"state":"ON","effect":"Forest"}')
    assert backend.set_effect.call_args.args == (0xC2, None, None)
    backend.set_power.assert_not_called()
    backend.reset_mock()
    _command(bridge, client, b'{"state":"OFF","color":{"r":9,"g":9,"b":9}}')
    assert backend.set_power.call_args.args == (False, None)
    backend.set_color.assert_not_called()
    backend.reset_mock()
    bridge._on_message(client, None, SimpleNamespace(topic="lumable/other/light/set", payload=b'{"state":"OFF"}'))
    backend.set_power.assert_not_called()


def test_stopping_says_offline_itself():
    bridge, client, statuses = _bridge()
    bridge.start()
    bridge._on_connect(client, None, None, SimpleNamespace(is_failure=False))
    client.published.clear()
    bridge.stop()
    assert client.published == [(TOPICS.availability, "offline", True)]
    assert statuses[-1][0] == "stopped"


# -- The real paho client against a broker ---------------------------------


class _Broker:
    """Just enough MQTT 3.1.1 for one client: CONNECT, PUBLISH (QoS 0/1),
    SUBSCRIBE, PINGREQ, DISCONNECT, and sending it a PUBLISH."""

    def __init__(self):
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.connect_packet = b""
        self.published: list[tuple[str, bytes, bool]] = []
        self.subscribed: list[str] = []
        self.disconnected = threading.Event()
        self.conn = None
        threading.Thread(target=self._serve, daemon=True).start()

    def _read(self, n):
        data = b""
        while len(data) < n:
            chunk = self.conn.recv(n - len(data))
            if not chunk:
                raise ConnectionError
            data += chunk
        return data

    def _packet(self):
        header = self._read(1)[0]
        length, shift = 0, 0
        while True:
            byte = self._read(1)[0]
            length |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                break
        return header, self._read(length)

    def _serve(self):
        self.conn, _ = self.server.accept()
        try:
            while True:
                header, body = self._packet()
                kind = header >> 4
                if kind == 1:
                    self.connect_packet = body
                    self.conn.sendall(b"\x20\x02\x00\x00")
                elif kind == 3:
                    qos = (header >> 1) & 3
                    size = int.from_bytes(body[:2], "big")
                    topic = body[2:2 + size].decode()
                    rest = body[2 + size:]
                    if qos:
                        self.conn.sendall(b"\x40\x02" + rest[:2])
                        rest = rest[2:]
                    self.published.append((topic, rest, bool(header & 1)))
                elif kind == 8:
                    packet_id, size = body[:2], int.from_bytes(body[2:4], "big")
                    self.subscribed.append(body[4:4 + size].decode())
                    self.conn.sendall(b"\x90\x03" + packet_id + b"\x01")
                elif kind == 12:
                    self.conn.sendall(b"\xd0\x00")
                elif kind == 14:
                    self.disconnected.set()
                    return
        except (ConnectionError, OSError):
            self.disconnected.set()

    def send(self, topic, payload):
        body = len(topic).to_bytes(2, "big") + topic.encode() + payload
        self.conn.sendall(bytes((0x30, len(body))) + body)

    def close(self):
        for sock in (self.conn, self.server):
            if sock is not None:
                sock.close()


def _wait(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_the_real_client_against_a_broker():
    pytest.importorskip("paho.mqtt.client")
    broker = _Broker()
    backend = MagicMock()
    backend.status.return_value = {"power": True}
    statuses = []
    bridge = MqttBridge(backend, _config(port=broker.port, username="ha"), "secret", sw_version="0.4.6",
                        on_status=lambda *s: statuses.append(s))
    try:
        bridge.start()
        assert _wait(lambda: (CONNECTED, "") in statuses), statuses
        # The will and the login went in the CONNECT itself.
        assert b"offline" in broker.connect_packet and TOPICS.availability.encode() in broker.connect_packet
        assert b"ha" in broker.connect_packet and b"secret" in broker.connect_packet
        assert _wait(lambda: TOPICS.command in broker.subscribed)
        assert _wait(lambda: (TOPICS.availability, b"online", True) in broker.published)
        bridge.update(STATUS, {"Forest": 0xC2}, "Govee H617A")
        assert _wait(lambda: any(topic == TOPICS.state for topic, _p, _r in broker.published))
        sent = {topic: (json.loads(payload) if payload.startswith(b"{") else payload, retain)
                for topic, payload, retain in broker.published}
        assert sent[TOPICS.discovery][0]["unique_id"] == f"{NODE}_light" and sent[TOPICS.discovery][1]
        assert sent[TOPICS.state] == ({"state": "ON", "brightness": 40, "color_mode": "rgb",
                                       "color": {"r": 0, "g": 255, "b": 0}, "effect": None}, True)
        # Neither nonsense nor an app that turns a command down may end paho's
        # thread: the next command must still arrive.
        broker.send(TOPICS.command, b'{"state":"ON","brightness":NaN,"color":{"r":1,"g":2,"b":Infinity}}')
        backend.set_brightness.side_effect = ValueError("turned down")
        broker.send(TOPICS.command, b'{"state":"ON","brightness":50}')
        assert _wait(lambda: backend.set_brightness.called)
        broker.send(TOPICS.command, b'{"state":"ON","color":{"r":10,"g":20,"b":30}}')
        assert _wait(lambda: backend.set_color.called)
        assert backend.set_color.call_args.args == (10, 20, 30, None)
    finally:
        bridge.stop()
        assert broker.disconnected.wait(5)
        broker.close()
    assert (TOPICS.availability, b"offline", True) in broker.published


# -- The card in the app ---------------------------------------------------


@pytest.fixture
def window():
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    yield window
    window._mqtt.shutdown()
    window.close()
    window.deleteLater()
    app.processEvents()


def test_without_pro_the_switch_opens_the_licence_and_stays_off(window, monkeypatch):
    monkeypatch.setattr("app.mqtt.controller.can_use", lambda _feature: False)
    shown = []
    monkeypatch.setattr(window, "_show_license_overlay", lambda: shown.append(True))
    window.mqtt_enable_button.setChecked(True)
    window._mqtt._on_toggle_enabled()
    assert shown == [True]
    assert not window.mqtt_enable_button.isChecked()
    assert not window._mqtt.is_running()
    assert not window._settings.get("mqtt", {}).get("enabled")
    # Saved as on (a licence that lapsed): still not started.
    window._settings["mqtt"] = {"enabled": True, "host": "10.0.0.2"}
    window._mqtt.apply_settings()
    assert not window._mqtt.is_running() and window._mqtt.state() == "locked"
    assert window.mqtt_status_label.text() == window._tr("mqtt.status_locked")


def test_with_pro_it_connects_with_the_password_it_was_given(window, monkeypatch):
    monkeypatch.setattr("app.mqtt.controller.can_use", lambda _feature: True)
    made = []

    class _Fake:
        def __init__(self, backend, config, password, **kwargs):
            made.append((config, password))
            self.updates = []

        def start(self):
            pass

        def stop(self):
            pass

        def update(self, *args):
            self.updates.append(args)

    window._mqtt._bridge_factory = _Fake
    window.mqtt_password_field.setText("broker-pass")
    window._mqtt._on_password_entered()
    stored = window._settings["mqtt"]["password"]
    assert stored.startswith("dpapi:") and "broker-pass" not in json.dumps(window._settings)
    assert window.mqtt_password_field.text() == ""
    assert window._mqtt.state() == "off" and made == []
    window.mqtt_host_field.setText("192.168.1.10")
    window._mqtt._on_fields_changed()
    window.mqtt_enable_button.setChecked(True)
    window._mqtt._on_toggle_enabled()
    assert window._mqtt.is_running()
    config, password = made[-1]
    assert (config["host"], config["port"], password) == ("192.168.1.10", 1883, "broker-pass")
    assert config["node_id"].startswith("lumable_")
    window._mqtt.publish()
    assert window._mqtt._bridge.updates
    window._mqtt._forget_password()
    assert window._settings["mqtt"]["password"] == "" and made[-1][1] == ""
    window.mqtt_tls_button.setChecked(True)
    window._mqtt._on_tls_toggled()
    assert made[-1][0]["port"] == 8883 and made[-1][0]["tls"]
    window._mqtt.relocalize()
    assert window.mqtt_card.title_label.text() == window._tr("mqtt.title")


def test_the_effects_are_offered_by_their_names_in_the_app(window):
    from app.ble_drivers.govee_h617a import GoveeH617ADriver

    assert window._mqtt.effects() == {}
    window._ble._driver = GoveeH617ADriver()
    window._is_connected = True
    try:
        effects = window._mqtt.effects()
    finally:
        window._is_connected = False
    assert 0 not in effects.values()
    assert effects[window._tr("effect.govee_forest")] == 0xC2
    assert len(set(effects.values())) == len(GoveeH617ADriver().effects) - 1
