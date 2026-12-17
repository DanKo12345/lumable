from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.panels.card_header import pro_badge
from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.widgets import StaticPopupComboBox
from app.widgets.band_meter import BandMeter
from app.widgets.collapsing_row import CollapsingRow
from app.widgets.color_swatch import ColorSwatch
from app.widgets.music_wave import MusicWave
from app.widgets.sync_controls import FineTuneButton, ResponseProfiles, SyncTabs, ZoneAction, _font, _icon, _ink

_PROFILES = {
    "soft": ("waves", "#86cefa"),
    "balance": ("audio-lines", "#c8aeff"),
    "pulse": ("zap", "#ff9e7d"),
}


class MusicStudio(QWidget):
    """Keep the live display above the fold as optional rows open."""

    def __init__(self):
        super().__init__()
        self.setObjectName("musicStudio")
        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(2, 2, 2, 6)
        self.content.setSpacing(0)
        self.options = QBoxLayout(QBoxLayout.LeftToRight)
        self.visual = QWidget()
        self.visual.setObjectName("musicDisplay")
        self.details = QWidget()
        self.details.setLayout(self.options)
        self.details.hide()

    def toggle_details(self, opened):
        self.details.setVisible(opened)
        self.fit_visual()

    def fit_visual(self):
        height = min(320, round(self.width() * .267))
        if not self.details.isHidden():
            height -= 120
        self.visual.setFixedHeight(max(119, height - self.gate.height()))

    def resizeEvent(self, event):
        narrow = event.size().width() < 895
        self.options.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        self.options.setSpacing(0 if narrow else 44)
        self.fit_visual()


class _SourceRow(QWidget):
    def __init__(self, host):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(3)
        self.grid.setColumnStretch(1, 1)
        host.music_source_segment = SyncTabs([
            ("system", host._tr("music.source_system")),
            ("mic", host._tr("music.source_mic")),
        ], icons=("monitor", "mic"))
        self.grid.addWidget(host.music_source_segment, 0, 0)
        self.device = host.music_source_combo = _DeviceChoice(lambda: host._theme_tokens, lambda: host._is_dark)
        self.device.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.device.setFixedHeight(40)
        self.device.setMinimumWidth(128)
        self.device.setCursor(Qt.PointingHandCursor)
        self.device.setToolTip(host._tr("music.source_hint"))
        self.grid.addWidget(self.device, 0, 1)
        host.music_lock_label = pro_badge(host, "music.pro_locked")
        self.grid.addWidget(host.music_lock_label, 0, 2)
        self.status = host.music_status_label = QLabel(host._tr("music.status_off"))
        self.status.setObjectName("settingsRowStatus")
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.status.setWordWrap(True)
        self.status.setMaximumWidth(250)
        self.grid.addWidget(self.status, 0, 3)
        host.music_toggle_button = host._button(host._tr("music.toggle_off"), "accent_soft")
        host.music_toggle_button.setCheckable(True)
        host.music_toggle_button.setFixedSize(max(158, host._sz(158)), host._sz(42))
        self.grid.addWidget(host.music_toggle_button, 0, 4)
        self._compact = False

    def resizeEvent(self, event):
        compact = event.size().width() < 865
        if self._compact == compact:
            return
        self._compact = compact
        self.grid.removeWidget(self.device)
        self.grid.removeWidget(self.status)
        if compact:
            self.grid.addWidget(self.device, 1, 0, 1, 2)
            self.grid.addWidget(self.status, 1, 2, 1, 3)
        else:
            self.grid.addWidget(self.device, 0, 1)
            self.grid.addWidget(self.status, 0, 3)


class _DeviceChoice(StaticPopupComboBox):
    microphone = False

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setFont(_font(self, 14))
            color = _ink("accent_start" if self.hasFocus() or self.underMouse() else "text_soft")
            center = self.height() / 2
            painter.fillRect(0, int(center) - 10, 1, 20, _ink("surface_line"))
            _icon(painter, "mic" if self.microphone else "volume-2", 16, center, 17, color)
            painter.setPen(_ink())
            text = painter.fontMetrics().elidedText(self.currentText(), Qt.ElideRight, max(0, self.width() - 76))
            painter.drawText(self.rect().adjusted(42, 0, -26, 0), Qt.AlignVCenter, text)
            _icon(painter, "chevron-down", 52 + painter.fontMetrics().horizontalAdvance(text), center, 15, color)


class _OutputColor(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(20, 26)
        self.clear()

    def clear(self):
        self.color = QColor()
        self.update()

    def set_color(self, red, green, blue):
        color = QColor(red, green, blue)
        if color != self.color:
            self.color = color
            self.update()

    def paintEvent(self, event):
        if self.color.isValid():
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QPen(_ink("surface_border"), 1))
                painter.setBrush(self.color)
                painter.drawEllipse(QPointF(10, 13), 7, 7)


def _build_display(host, panel):
    layout = QVBoxLayout(panel.visual)
    layout.setContentsMargins(12, 3, 12, 8)
    layout.setSpacing(0)
    toolbar = QHBoxLayout()
    toolbar.setContentsMargins(6, 0, 0, 0)
    toolbar.setSpacing(6)
    host.music_preview_slot = QWidget()
    host.music_preview_slot.setFixedHeight(0)
    preview = QHBoxLayout(host.music_preview_slot)
    preview.setContentsMargins(0, 0, 0, 0)
    host.music_preview = _OutputColor()
    host.music_preview.hide()
    preview.addWidget(host.music_preview)
    host.music_output_label = QLabel(host._tr("music.output_color"))
    host.music_output_label.setObjectName("sceneReadout")
    preview.addWidget(host.music_output_label)
    toolbar.addWidget(host.music_preview_slot)
    toolbar.addStretch()
    host.music_check_button = ZoneAction("audio-lines", host._tr("music.check_sound"))
    toolbar.addWidget(host.music_check_button)
    layout.addLayout(toolbar)
    host.music_wave = MusicWave()
    layout.addWidget(host.music_wave, 1)
    panel.content.addWidget(panel.visual)


class _BandButton(QPushButton):
    def __init__(self, meter):
        super().__init__()
        self.setFixedHeight(54)
        self.meter = meter
        self.compact = False
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(4, 4, 30, 4)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(2, 1)
        self.grid.addWidget(meter, 0, 2)

    def resizeEvent(self, event):
        compact = event.size().width() < 244
        if compact != self.compact:
            self.compact = compact
            self.grid.removeWidget(self.meter)
            if compact:
                self.grid.addWidget(self.meter, 1, 0, 1, 3)
            else:
                self.grid.addWidget(self.meter, 0, 2)
        super().resizeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            _icon(painter, "chevron-down", self.width() - 22, 22 if self.compact else 27, 15, _ink("text_soft"))


def _build_bands(host, panel):
    host.music_bands_row = QWidget()
    row = QHBoxLayout(host.music_bands_row)
    row.setContentsMargins(4, 13, 4, 13)
    row.setSpacing(12)
    host.music_band_captions = {}
    host.music_band_meters = {}
    for band in ("bass", "mid", "treble"):
        if band != "bass":
            divider = Hairline(vertical=True)
            divider.setFixedHeight(36)
            row.addWidget(divider)
        meter = host.music_band_meters[band] = BandMeter()
        meter.setFixedHeight(5)
        item = _BandButton(meter)
        item.setObjectName("musicBand")
        item.setCursor(Qt.PointingHandCursor)
        swatch = ColorSwatch(lambda: host._theme_tokens, flat=True)
        setattr(host, f"music_{band}_swatch", swatch)
        caption = host.music_band_captions[band] = QLabel(host._tr(f"music.band_{band}"))
        caption.setObjectName("sceneFormHeading")
        for widget in (swatch, caption, meter):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents)
        item.grid.addWidget(swatch, 0, 0)
        item.grid.addWidget(caption, 0, 1)
        item.clicked.connect(swatch.clicked)
        row.addWidget(item, 1)
    panel.content.addWidget(host.music_bands_row)
    panel.content.addWidget(Hairline())


def _slider_row(host, key, accent):
    slider = host._slider(accent)
    slider.setRange(0, 100)
    slider.setFixedHeight(44)
    value = host._pill("")
    setattr(host, f"music_{key}_slider", slider)
    setattr(host, f"music_{key}_value", value)
    row = host._slider_row(host._tr(f"music.{key}"), slider, value, f"music.{key}")
    row.setSpacing(8)
    width = max(124, host._sz(124)) if key == "gate" else max(178, host._sz(184))
    host._slider_labels[f"music.{key}"].setFixedWidth(width)
    return row


def _build_tuning(host, panel):
    host.music_gate_row = QWidget()
    gate = _slider_row(host, "gate", "green")
    gate.setContentsMargins(2, 0, 2, 0)
    host.music_gate_row.setLayout(gate)
    host.music_calibrate_button = QPushButton(host._tr("music.calibrate"))
    host.music_calibrate_button.setObjectName("musicCalibrateButton")
    host.music_calibrate_button.setCursor(Qt.PointingHandCursor)
    gate.addSpacing(12)
    gate.addWidget(host.music_calibrate_button)
    panel.gate = host.music_gate_slot = CollapsingRow(host.music_gate_row, host._sz(5))
    panel.content.addWidget(panel.gate)
    panel.content.addSpacing(21)
    host.music_reaction_label = QLabel(host._tr("ambient.profile_title"))
    host.music_reaction_label.setObjectName("syncProfileHeading")
    panel.content.addWidget(host.music_reaction_label)
    panel.content.addSpacing(15)
    host.music_profiles = ResponseProfiles(
        [(key, host._tr(f"music.profile.{key}")) for key in _PROFILES],
        art=_PROFILES, prefix="music.profile",
    )
    panel.content.addWidget(host.music_profiles)
    panel.content.addSpacing(23)
    panel.content.addWidget(Hairline())
    panel.content.addSpacing(12)
    host.music_fine_tune = FineTuneButton()
    host.music_fine_tune.setText(host._tr("ambient.fine_tune"))
    host.music_fine_tune.toggled.connect(panel.toggle_details)
    panel.content.addWidget(host.music_fine_tune)
    panel.options.setContentsMargins(4, 0, 4, 0)
    for group in ((("speed", "blue"), ("beat", "purple"), ("sensitivity", "red")),
                  (("saturation", "purple"), ("smoothing", "blue"))):
        column = QVBoxLayout()
        column.setSpacing(0)
        for key, accent in group:
            column.addLayout(_slider_row(host, key, accent))
        column.addStretch()
        panel.options.addLayout(column, 1)
    panel.content.addWidget(panel.details)


def build_music_section(host: PanelHost) -> QWidget:
    panel = host.music_card = MusicStudio()
    panel.content.addWidget(_SourceRow(host))
    panel.content.addWidget(Hairline())
    panel.content.addSpacing(16)
    _build_display(host, panel)
    _build_bands(host, panel)
    _build_tuning(host, panel)
    return panel
