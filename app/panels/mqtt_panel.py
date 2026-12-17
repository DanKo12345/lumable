from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit

from app.panels.studio_section import StudioSection
from app.panels.types import PanelHost
from app.widgets.studio_action import StudioAction
from app.widgets.themed_line_edit import ThemedLineEdit

_LABEL_WIDTH = 110


def _row(host: PanelHost) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(host._sz(10))
    return row


def _field_row(host: PanelHost, key: str, field: ThemedLineEdit, *, stretch: bool = True) -> tuple[QHBoxLayout, QLabel]:
    row = _row(host)
    label = QLabel(host._tr(key))
    label.setObjectName("sliderLabel")
    label.setMinimumWidth(host._sz(_LABEL_WIDTH))
    row.addWidget(label, 0, Qt.AlignVCenter)
    row.addWidget(field, 1 if stretch else 0, Qt.AlignVCenter)
    return row, label


def build_mqtt_section(host: PanelHost) -> StudioSection:
    """MQTT: the strip as a Home Assistant light, found by MQTT discovery. A Pro
    feature; off until the person turns it on and names their broker."""
    host.mqtt_card = StudioSection(host._tr("mqtt.title"), host._tr("mqtt.subtitle"), icon="network")

    top = _row(host)
    host.mqtt_enable_button = StudioAction(host._tr("mqtt.off_button"))
    host.mqtt_enable_button.setCheckable(True)
    host.mqtt_enable_button.setMinimumWidth(host._sz(120))
    host.mqtt_status_label = QLabel(host._tr("mqtt.status_off"))
    host.mqtt_status_label.setObjectName("timerConnect")
    host.mqtt_status_label.setWordWrap(True)
    top.addWidget(host.mqtt_enable_button, 0, Qt.AlignVCenter)
    top.addWidget(host.mqtt_status_label, 1, Qt.AlignVCenter)
    host.mqtt_card.content_layout.addLayout(top)

    host.mqtt_host_field = ThemedLineEdit()
    host.mqtt_host_field.setPlaceholderText(host._tr("mqtt.host_placeholder"))
    row, host.mqtt_host_label = _field_row(host, "mqtt.host", host.mqtt_host_field)
    host.mqtt_card.content_layout.addLayout(row)

    host.mqtt_port_field = ThemedLineEdit()
    host.mqtt_port_field.setFixedWidth(host._sz(110))
    row, host.mqtt_port_label = _field_row(host, "mqtt.port", host.mqtt_port_field, stretch=False)
    host.mqtt_tls_button = StudioAction(host._tr("mqtt.tls"))
    host.mqtt_tls_button.setCheckable(True)
    row.addWidget(host.mqtt_tls_button, 0, Qt.AlignVCenter)
    row.addStretch(1)
    host.mqtt_card.content_layout.addLayout(row)

    host.mqtt_user_field = ThemedLineEdit()
    row, host.mqtt_user_label = _field_row(host, "mqtt.username", host.mqtt_user_field)
    host.mqtt_card.content_layout.addLayout(row)

    # Never shown back: typed, encrypted for this Windows user, and cleared.
    host.mqtt_password_field = ThemedLineEdit()
    host.mqtt_password_field.setEchoMode(QLineEdit.Password)
    row, host.mqtt_password_label = _field_row(host, "mqtt.password", host.mqtt_password_field)
    host.mqtt_forget_password_button = StudioAction(host._tr("mqtt.forget_password"))
    row.addWidget(host.mqtt_forget_password_button, 0, Qt.AlignVCenter)
    host.mqtt_card.content_layout.addLayout(row)

    host.mqtt_note = QLabel(host._tr("mqtt.note"))
    host.mqtt_note.setObjectName("timerConnect")
    host.mqtt_note.setWordWrap(True)
    host.mqtt_card.content_layout.addWidget(host.mqtt_note)
    return host.mqtt_card
