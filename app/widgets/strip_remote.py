"""Shared strip controls pinned above the section list."""

from PySide6.QtCore import QEvent, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.theme import theme_manager
from app.widgets.liquid_button import LiquidButton
from app.widgets.sync_controls import _icon, _ink


class _PowerButton(LiquidButton):
    """Keep the original action text for keyboard and assistive clients."""

    def setText(self, text):
        super().setText(text)
        self.setAccessibleName(text)
        self.setToolTip(text)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.45)
            fill = _ink("surface_line" if self._role == "ghost" else "accent_start")
            if self.underMouse():
                fill = fill.lighter(112)
            p.setBrush(fill)
            p.setPen(QPen(_ink("text"), 1.5) if self.hasFocus() else Qt.NoPen)
            pad = 5 if self.isDown() else 3
            p.drawEllipse(QRectF(self.rect()).adjusted(pad, pad, -pad, -pad))
            ink = _ink("text") if self._role == "ghost" else QColor("#102138")
            glyph = "search" if self._role == "accent" else "power"
            _icon(p, glyph, self.width() / 2 - 9, self.height() / 2, 18, ink)


class _Line(QLabel):
    """Display long BLE names without changing the full name used by Settings."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as p:
            text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
            p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, text)


class _Glyph(QWidget):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.setFixedSize(16, 20)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as p:
            _icon(p, self.name, 0, self.height() / 2, 16, _ink("text_soft"))


class StripRemote(QWidget):
    def __init__(self, host, manage):
        super().__init__()
        self.host = host
        self._manage = manage
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        column = QVBoxLayout(self)
        column.setContentsMargins(9, 6, 8, 4)
        column.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(3)
        column.addLayout(head)
        card = host.device_status_card = QPushButton()
        card.setObjectName("statusCard")
        card.setFlat(True)
        card.setCursor(Qt.PointingHandCursor)
        card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        card.setMinimumHeight(52)
        card.clicked.connect(self._choose_device)
        head.addWidget(card, 1)
        lines = QVBoxLayout(card)
        lines.setContentsMargins(5, 2, 2, 2)
        lines.setSpacing(0)
        name = QHBoxLayout()
        name.setSpacing(3)
        host.device_status_hint = _Line()
        host.device_status_hint.setObjectName("stripName")
        name.addWidget(host.device_status_hint, 1)
        self.extra = QLabel()
        self.extra.hide()
        name.addWidget(self.extra)
        self.chevron = _Glyph("chevron-down")
        name.addWidget(self.chevron)
        lines.addLayout(name)
        status = QHBoxLayout()
        status.setSpacing(6)
        host.device_status_dot = QLabel()
        host.device_status_dot.setFixedSize(8, 8)
        host.device_status_dot.setStyleSheet(f"background: {host._theme_tokens['muted']}; border-radius: 4px;")
        status.addWidget(host.device_status_dot)
        host.device_status = _Line(host._tr("device.status.not_connected"))
        host.device_status.setObjectName("statusText")
        host.device_status.setMinimumHeight(19)
        status.addWidget(host.device_status, 1)
        lines.addLayout(status)

        host.power_button = _PowerButton()
        host.power_button.setFixedSize(42, 42)
        host.power_button.setCheckable(True)
        head.addWidget(host.power_button)

        row = QHBoxLayout()
        row.setContentsMargins(5, 0, 4, 0)
        row.setSpacing(4)
        row.addWidget(_Glyph("sun"))
        self.level = host._slider("blue")
        self.level.set_render_scale(.74)
        self.level.setTracking(False)
        self.level.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        row.addWidget(self.level, 1)
        self.percent = QLabel()
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.percent.setFixedWidth(39)
        row.addWidget(self.percent)
        column.addLayout(row)
        source = host.brightness_slider
        source.valueChanged.connect(self.sync_level)
        source.rangeChanged.connect(self.sync_level)
        source.installEventFilter(self)
        host.effect_combo.currentIndexChanged.connect(self.sync_level)
        host.software_fx_toggle.toggled.connect(self.sync_level)
        self.level.sliderMoved.connect(self._preview)
        self.level.valueChanged.connect(self._dim)
        self.retranslate()
        self.sync_level()

    def retranslate(self):
        self.level.setAccessibleName(self.host._tr("slider.brightness"))
        self.host.device_status_card.setAccessibleName(self.host._tr("device.title"))

    def set_extras(self, count):
        self.extra.setText(f"+{count}" if count else "")
        self.extra.setVisible(self.host._is_connected and bool(count))

    def _choose_device(self):
        host = self.host
        addresses = host._ble.mirror_addresses() if host._is_connected else []
        if not addresses:
            self._manage()
            return
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.addSection(host._tr("device.make_primary"))
        for address in addresses:
            label = host._ble_events._device_name_for_address(address)
            action = menu.addAction(label.replace("&", "&&"))
            action.triggered.connect(lambda checked=False, a=address, n=label: host._ble_events.promote_device(a, n))
        menu.addSeparator()
        menu.addAction(host._tr("device.title")).triggered.connect(self._manage)
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.EnabledChange:
            self.sync_level()
        return super().eventFilter(obj, event)

    def _preview(self, value):
        self.percent.setText(f"{value}%")
        self.level.set_display_value(float(value))

    def sync_level(self):
        host = self.host
        source = host.brightness_slider
        self.extra.setVisible(host._is_connected and bool(self.extra.text()))
        enabled = (not host._is_connected or host.power_button.isChecked()) and host._color_ctrl.can_dim()
        self.level.setEnabled(enabled)
        self.percent.setEnabled(enabled)
        if self.level.isSliderDown() and enabled:
            return
        with QSignalBlocker(self.level):
            self.level.setRange(source.minimum(), source.maximum())
            self.level.setValue(source.value())
        self._preview(source.value())

    def _dim(self, value):
        if self.level.isEnabled():
            self.host._color_ctrl.dim(value)
        self.sync_level()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            gradient = QLinearGradient(0, 0, self.width(), self.height())
            gradient.setColorAt(0, QColor("#243040" if theme_manager.is_dark else "#e2effd"))
            gradient.setColorAt(1, QColor("#1c1e22" if theme_manager.is_dark else "#edf1f6"))
            p.setBrush(gradient)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(self.rect()), 12, 12)
