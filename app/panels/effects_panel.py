from __future__ import annotations

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.ble import EFFECTS
from app.panels.diy_panel import build_diy_section
from app.panels.list_rows import Hairline
from app.panels.software_effects_panel import build_software_controls
from app.panels.types import PanelHost
from app.scene_looks import look_for
from app.theme import theme_manager
from app.widgets import EffectPreviewStrip
from app.widgets.effect_art import EffectArt, PaletteStrip
from app.widgets.effect_gallery import EffectGrid, EffectTile, EffectTitle, accent, glyph, ink, tool
from app.widgets.segmented_control import SegmentedControl
from app.widgets.themed_line_edit import ThemedLineEdit


def build_effects_section(host: PanelHost) -> QWidget:
    host.effects_card = EffectsPanel(host)
    return host.effects_card


class EffectsPanel(QWidget):
    """The gallery is a view of the existing effect selectors, never a second player."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setObjectName("effectStudio")
        self.page = "strip"
        self.prefs = host._settings.setdefault("effect_gallery", {"expanded": False, "favorites": []})
        self._layout_key = None
        self._dirty = True
        self._viewport = None
        self._base = QColor("#80abff")
        self._entries = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 0)
        outer.setSpacing(12)
        self.bar = QBoxLayout(QBoxLayout.LeftToRight)
        self.tabs = SegmentedControl([("strip", ""), ("software", ""), ("custom", "")])
        self.tabs.set_metrics(pad=14)
        self.tabs.set_icon_painter(self._paint_tab, (16, 16))
        self.tabs.selected.connect(self.switch)
        self.bar.addWidget(self.tabs, 0, Qt.AlignLeft)
        self.filters = QWidget()
        row = QHBoxLayout(self.filters)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        row.addStretch()
        self.stars = QToolButton()
        self.stars.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.stars.setCheckable(True)
        self.stars.toggled.connect(self._filter)
        self.stars.setMinimumHeight(36)
        row.addWidget(self.stars)
        self.search = ThemedLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(38)
        self.search.setMaximumWidth(277)
        self.search.setMinimumWidth(140)
        self.search_icon = self.search.addAction(glyph("search", ink(True)), ThemedLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        row.addWidget(self.search, 1)
        self.bar.addWidget(self.filters, 1)
        outer.addLayout(self.bar)
        outer.addWidget(Hairline())
        self.gallery = QWidget()
        body = QVBoxLayout(self.gallery)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.controls = QWidget()
        self.layout_grid = QGridLayout(self.controls)
        self.layout_grid.setContentsMargins(0, 1, 4, 10)
        self.layout_grid.setHorizontalSpacing(20)
        self.layout_grid.setVerticalSpacing(6)
        body.addWidget(self.controls)

        host.effect_combo = EffectTitle(host)
        host.effect_combo.setIconSize(QSize(34, 18))
        host._effect_key_by_code = {effect.code: effect.key for effect in EFFECTS}
        host.effect_preview = EffectPreviewStrip()
        host.speed_slider = host._slider("purple")
        host.speed_slider.setRange(0, 100)
        host.speed_value = host._pill("60%")
        body.addWidget(build_software_controls(host))
        self.divider = Hairline()
        body.addWidget(self.divider)
        self.gap = QWidget()
        self.gap.setFixedHeight(16)
        body.addWidget(self.gap)
        self.title = QWidget()
        line = QHBoxLayout(self.title)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(2)
        self.stop = QToolButton()
        self.stop.clicked.connect(self._stop)
        for button in (self.stop, host.software_fx_toggle):
            button.setFixedSize(32, 34)
            button.setIconSize(QSize(22, 22))
            line.addWidget(button)
        for combo in (host.effect_combo, host.software_fx_combo):
            combo.disclosure.connect(self._fold)
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            line.addWidget(combo, 1)
        self.star = QToolButton()
        self.star.setFixedSize(34, 34)
        self.star.clicked.connect(self._star_current)
        line.addWidget(self.star)
        self.art = EffectArt()
        self.art.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.palette = PaletteStrip()
        self.caption = QLabel()
        self.caption.setObjectName("sceneReadout")
        self.speed = self._row(host.speed_slider, host.speed_value, "effects.speed")
        self.software_speed = self._row(
            host.software_fx_speed_slider, host.software_fx_speed_value, "software_fx.speed",
        )
        self.brightness = host._slider("blue")
        self.brightness.setRange(0, 100)
        self.brightness.setTracking(False)
        self.value = host._pill("100%")
        self.value.clicked.connect(lambda: host._edit_slider_value(self.brightness, self.value, suffix="%"))
        host.software_fx_speed_value.clicked.connect(
            lambda: host._edit_slider_value(host.software_fx_speed_slider, host.software_fx_speed_value, suffix="%")
        )
        self.level = self._row(self.brightness, self.value, "slider.brightness")
        self.brightness.sliderMoved.connect(lambda v: self.value.setText(f"{v}%"))
        self.brightness.valueChanged.connect(self._dim)
        host.brightness_slider.valueChanged.connect(self._sync_level)
        host.brightness_slider.rangeChanged.connect(self._sync_level)
        host.software_fx_combo.currentIndexChanged.connect(self.sync_selection)
        host.software_fx_toggle.toggled.connect(self.sync_selection)
        host.effect_combo.installEventFilter(self)
        self.grid = EffectGrid()
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        body.addWidget(self.grid, 1)
        body.addWidget(self.empty, 1)
        outer.addWidget(self.gallery, 1)
        for child in (self.title, self.art, self.palette, self.caption, self.speed, self.software_speed,
                      self.level, host.effect_preview):
            child.setParent(self.controls)
            child.hide()
        self.custom = build_diy_section(host)
        outer.addWidget(self.custom)
        self.custom.hide()
        self._sync_level()

    def _row(self, slider, value, key):
        widget = QWidget()
        if key == "slider.brightness":
            layout = QHBoxLayout()
            layout.setContentsMargins(0, 0, 0, 0)
            self.sun = QLabel()
            layout.addWidget(self.sun)
            self.level_label = QLabel()
            self.level_label.setObjectName("sliderLabel")
            layout.addWidget(self.level_label)
            layout.addWidget(slider, 1)
            layout.addWidget(value, 0, Qt.AlignVCenter)
        else:
            layout = self.host._slider_row(self.host._tr(key), slider, value, key)
            self.host._slider_labels[key].setFixedWidth(82)
        widget.setLayout(layout)
        return widget

    def _paint_tab(self, painter, rect, key, active, enabled):
        name = {"strip": "lightbulb", "software": "orbit", "custom": "pen-tool"}[key]
        glyph(name, accent() if active else ink(True)).paint(painter, rect.toRect())

    def relocalize(self):
        tr = self.host._tr
        self.tabs.set_labels({"strip": tr("effects.strip"), "software": tr("software_fx.title"),
                              "custom": tr("effects.custom")})
        self.tabs.set_tooltips({"strip": tr("effects.subtitle"), "software": tr("software_fx.subtitle"),
                                "custom": tr("diy.subtitle")})
        self.tabs.setAccessibleName(tr("effects.title"))
        self.stars.setText(tr("effects.favorites"))
        self.search.setPlaceholderText(tr("effects.search"))
        self.search.setAccessibleName(tr("effects.search"))
        self.caption.setText(tr("effects.palette"))
        self.level_label.setText(tr("slider.brightness"))
        self.value.set_purpose(tr("slider.brightness"))
        self.brightness.setAccessibleName(tr("slider.brightness"))

    def _sync_level(self):
        source = self.host.brightness_slider
        with QSignalBlocker(self.brightness):
            self.brightness.setRange(source.minimum(), source.maximum())
            self.brightness.jump_to(source.value())
        self.value.setText(f"{source.value()}%")

    def _dim(self, value):
        if not self.host._color_ctrl.dim(value):
            self._sync_level()

    def _fold(self):
        self.prefs["expanded"] = not self.prefs["expanded"]
        self.host._queue_preferences("effect_gallery")
        self.sync_selection()

    def _stop(self):
        combo = self.host.effect_combo
        if combo.isEnabled() and combo.currentData():
            combo.setCurrentIndex(combo.findData(0))

    def switch(self, key):
        if self.page == key:
            return
        self.page = key
        self.tabs.set_current(key, animate=False)
        custom = key == "custom"
        self.custom.setVisible(custom)
        self.filters.setVisible(not custom)
        self.gallery.setVisible(not custom)
        with QSignalBlocker(self.search):
            self.search.clear()
        self.host.body_scroll.verticalScrollBar().setValue(0)
        self.refresh()

    def _combo(self):
        return self.host.software_fx_combo if self.page == "software" else self.host.effect_combo

    def _key(self, index):
        combo = self._combo()
        if self.page == "software":
            return "pc:" + str(combo.itemData(index))
        return self.host._effect_key_by_code.get(combo.itemData(index), "")

    def _activate(self, index):
        host = self.host
        combo = self._combo()
        if combo.itemData(index) is None:
            host._show_license_overlay()
            return
        if self.page == "software":
            combo.setCurrentIndex(index)
            if not host._software_fx_ui.is_running():
                host.software_fx_toggle.click()
            return
        if host._software_fx_ui.is_running():
            host._software_fx_ui.stop_if_running()
        if not combo.isEnabled():
            return
        if index == combo.currentIndex():
            host._queue_selected_effect()
        else:
            combo.setCurrentIndex(index)

    def _star_current(self):
        self._toggle_star(self._key(self._combo().currentIndex()))

    def _toggle_star(self, key):
        favorites = set(self.prefs["favorites"])
        self.prefs["favorites"] = sorted(favorites ^ {key})
        self.host._queue_preferences("effect_gallery")
        if self.stars.isChecked():
            self._filter()
        else:
            self.sync_selection()

    def _set_star(self, button, key):
        active = key in self.prefs["favorites"]
        color = ("#ffd38a" if theme_manager.is_dark else "#af6000") if active else ink(True)
        tool(button, "star", self.host._tr("effects.remove" if active else "effects.add"), color)
        button.setCheckable(True)
        button.setChecked(active)

    def refresh(self):
        self._dirty = True
        if not self.isVisible():
            return
        self._size_panel()
        if self.page == "custom":
            return
        self._dirty = False
        self._base = self.host._current_color()
        self._dark = theme_manager.is_dark
        self.search_icon.setIcon(glyph("search", ink(True)))
        self.sun.setPixmap(glyph("sun", ink(True)).pixmap(18, 18))
        self._filter()

    def refresh_theme(self):
        if getattr(self, "_dark", None) != theme_manager.is_dark:
            self.refresh()

    def _filter(self):
        if self.page == "custom":
            return
        tool(self.stars, "star", self.stars.text(), accent() if self.stars.isChecked() else ink(True))
        combo = self._combo()
        query = self.search.text().strip().casefold()
        self.grid.clear_tiles()
        self._entries.clear()
        presets = self.host._ble.effect_presets() if self.page == "strip" else ()
        for index in range(combo.count()):
            data = combo.itemData(index)
            key = self._key(index)
            if data == 0 or (self.stars.isChecked() and key not in self.prefs["favorites"]):
                continue
            title = combo.itemText(index)
            if query not in title.casefold():
                continue
            # Locked rows deliberately carry no command in the selector.
            code = data if self.page == "strip" else 0
            if data is None:
                if index >= len(presets):
                    continue
                key, code = presets[index].key, presets[index].code
            tile = EffectTile(title, key, code, self._base, data is None, self.grid.widget())
            tile.clicked.connect(lambda checked=False, i=index: self._activate(i))
            if data is None:
                tool(tile.favorite, "lock", self.host._tr("common.pro_badge"))
            else:
                tile.favorite.clicked.connect(lambda checked=False, name=key: self._toggle_star(name))
            self.grid.tiles.append(tile)
            self._entries[index] = tile
        self.grid.relayout(force=True)
        self.grid.setVisible(bool(self._entries))
        self.empty.setVisible(not self._entries)
        unsupported = self.page == "strip" and combo.count() <= 1
        self.empty.setText(self.host._tr("effects.unsupported" if unsupported else "effects.empty"))
        self.sync_selection()

    def sync_selection(self):
        if self.page == "custom" or self._dirty or not self.isVisible():
            return
        host = self.host
        combo = self._combo()
        pc = self.page == "software"
        expanded = self.prefs["expanded"]
        index = combo.currentIndex()
        key = self._key(index)
        code = 0 if pc else int(combo.currentData() or 0)
        if not key or index < 0:
            return
        running = host.software_fx_toggle.isChecked()
        for i, tile in self._entries.items():
            tile.setEnabled(pc or running or host.effect_combo.isEnabled() or tile.locked)
            tile.select(i == index and (running if pc else not running), expanded)
            if not tile.locked:
                self._set_star(tile.favorite, tile.key)
        host.effect_combo.setVisible(not pc)
        host.software_fx_combo.setVisible(pc)
        host.software_fx_preview_slot.setVisible(pc)
        host.software_fx_toggle.setVisible(pc)
        self.stop.setVisible(not pc and bool(code))
        self.stop.setEnabled(host.effect_combo.isEnabled())
        tool(self.stop, "circle-stop", host._tr("effects.stop"), accent())
        tool(host.software_fx_toggle, "circle-stop" if running else "circle-play",
             host._tr("effects.stop" if running else "diy.run"), accent())
        combo.expanded = expanded
        combo.setToolTip(combo.currentText() + " · " + host._tr("effects.collapse" if expanded else "effects.expand"))
        combo.setAccessibleName(combo.toolTip())
        combo.update()
        self.star.setVisible(expanded and (pc or bool(code)))
        self._set_star(self.star, key)
        self.art.set_source(key, code, self._base)
        self.art.animate(expanded and (pc or bool(code)))
        self.palette.colors = self.art.colors
        self.palette.update()
        self._sync_level()
        self._arrange()

    def _arrange(self):
        if self.page == "custom":
            return
        host = self.host
        pc = self.page == "software"
        expanded = self.prefs["expanded"]
        narrow = self.width() < 780
        speed = pc or not host.speed_slider.isHidden()
        dim = host._color_ctrl.can_dim()
        legacy = expanded and not pc and bool(host.effect_combo.currentData()) and not look_for(
            self._key(host.effect_combo.currentIndex())
        )
        self.bar.setDirection(QBoxLayout.TopToBottom if self.width() < 675 else QBoxLayout.LeftToRight)
        config = (pc, expanded, narrow, speed, dim, legacy)
        if self._layout_key == config:
            return
        self._layout_key = config
        self.divider.setVisible(expanded and not narrow)
        self.gap.setVisible(expanded and not narrow)
        self.sun.setVisible(not narrow)
        grid = self.layout_grid
        while grid.count():
            grid.takeAt(0).widget().hide()
        for column in range(3):
            grid.setColumnStretch(column, 0)

        def put(widget, row, column=0, rows=1, columns=1):
            grid.addWidget(widget, row, column, rows, columns)
            widget.show()

        speed_row = self.software_speed if pc else self.speed
        self.palette.setFixedHeight(21 if expanded else 13)
        if expanded:
            put(self.title, 0)
            put(self.caption, 1)
            put(host.effect_preview if legacy else self.palette, 2)
            if speed:
                put(speed_row, 3)
            if dim:
                put(self.level, 4)
            self.art.setMinimumHeight(140 if narrow else 188)
            put(self.art, 5 if narrow else 0, 0 if narrow else 1, 1 if narrow else 5)
            grid.setColumnStretch(0, 10)
            grid.setColumnStretch(1, 0 if narrow else 11)
        elif narrow:
            put(self.title, 0, 0, 1, 2)
            if speed:
                put(speed_row, 1)
            else:
                put(self.palette, 1)
            if dim:
                put(self.level, 1, 1)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, int(dim))
        else:
            put(self.title, 0)
            put(speed_row if speed else self.palette, 0, 1)
            if dim:
                put(self.level, 0, 2)
            grid.setColumnStretch(0, 10)
            grid.setColumnStretch(1, 13 if speed else 10)
            grid.setColumnStretch(2, 14 if dim else 0)
        self._size_panel()

    def _size_panel(self):
        if self._viewport is None:
            return
        height = self._viewport.height()
        if self.page == "custom":
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
        else:
            self.setFixedHeight(max(height, self.minimumSizeHint().height()))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj is self._viewport:
            self._size_panel()
        elif event.type() == QEvent.EnabledChange and obj is self.host.effect_combo:
            QTimer.singleShot(0, self, self.sync_selection)
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        if not self._dirty:
            self._arrange()

    def showEvent(self, event):
        if self._viewport is None:
            self._viewport = self.host.body_scroll.viewport()
            self._viewport.installEventFilter(self)
        self.refresh()
