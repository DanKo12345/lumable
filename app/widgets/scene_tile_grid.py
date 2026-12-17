"""Saved scenes as an adaptive tile grid (Apple Home style).

Each tile shows the scene's colour, name and target; clicking (or Enter/Space)
applies it, the trailing "…" zone opens the tile's menu. The grid re-lays itself
out into 1–4 columns from its actual width, spacing included, so it degrades
gracefully on narrow windows and compact UI densities.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from html import escape

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGridLayout, QRadioButton, QSlider, QWidget

from app.localization import localization_manager
from app.theme import qcolor_from_token, theme_manager
from app.widgets.lucide_icon import lucide_renderer

SCENE_ICONS = ("sunrise", "monitor", "circle-play", "lightbulb", "orbit", "sun", "moon", "power")

_ARROW_DELTAS = {
    Qt.Key_Left: (-1, 0),
    Qt.Key_Right: (1, 0),
    Qt.Key_Up: (0, -1),
    Qt.Key_Down: (0, 1),
}


@dataclass(frozen=True)
class SceneTileData:
    scene_id: str
    name: str
    color: str  # hex chip; empty string falls back to a neutral accent
    target_label: str
    level: str = ""
    icon: str = "lightbulb"
    brightness: int | None = None


def _mix(a: QColor, b: QColor, ratio: float) -> QColor:
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * ratio,
        a.greenF() + (b.greenF() - a.greenF()) * ratio,
        a.blueF() + (b.blueF() - a.blueF()) * ratio,
    )


class SceneBrightness(QSlider):
    """Preview a drag locally; valueChanged commits once on release."""

    def __init__(self, value: int, color: QColor, parent: QWidget) -> None:
        super().__init__(Qt.Horizontal, parent)
        self._color = color
        self.setRange(0, 100)
        self.setValue(value)
        self.setTracking(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)

    def wheelEvent(self, event) -> None:
        event.ignore()

    def _move(self, x: float) -> None:
        fraction = (x - 7) / max(1, self.width() - 14)
        self.setSliderPosition(max(self.minimum(), min(100, round(100 * fraction))))
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            event.ignore()
            return
        self.setSliderDown(True)
        self._move(event.position().x())

    def mouseMoveEvent(self, event) -> None:
        if self.isSliderDown():
            self._move(event.position().x())

    def mouseReleaseEvent(self, event) -> None:
        if self.isSliderDown() and event.button() == Qt.LeftButton:
            self._move(event.position().x())
            self.setSliderDown(False)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.isSliderDown():
            self.setSliderPosition(self.value())
            self.setSliderDown(False)
            self.update()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = theme_manager.is_dark
        color = QColor(self._color)
        if dark and color.lightness() < 90:
            color = color.lighter(180) if color.lightness() > 45 else QColor("#96a1b7")
        elif not dark and color.lightness() > 190:
            color = color.darker(125)
        x = 7 + (self.width() - 14) * self.sliderPosition() / 100
        y = self.height() / 2
        p.setPen(QPen(QColor(160, 164, 176, 85), 5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, y), QPointF(self.width() - 7, y))
        p.setPen(QPen(color, 5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, y), QPointF(x, y))
        if self.underMouse() or self.isSliderDown() or self.hasFocus():
            p.setBrush(Qt.white)
            p.setPen(QPen(color, 2))
            p.drawEllipse(QPointF(x, y), 6, 6)


class SceneTile(QRadioButton):
    """One scene in the grid; activating it applies that scene.

    A QRadioButton, not a plain widget or a checkbox: exactly one scene is in
    use at a time, so "one of a set, this is the current one" is the accurate
    thing to report. As a plain QWidget it announced itself as a generic client
    area, telling assistive tools neither that it could be activated nor which
    scene was live.
    """

    menu_requested = Signal(QPoint)  # global position to anchor the menu at

    _FALLBACK_COLOR = "#8fbfff"
    _MENU_W = 36  # unscaled width of the trailing "…" hit zone

    def __init__(self, data: SceneTileData, ui_scale: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._data = data
        self._color = QColor(data.color or self._FALLBACK_COLOR)
        if not self._color.isValid():
            self._color = QColor(self._FALLBACK_COLOR)
        self._s = max(0.6, float(ui_scale))
        self._hover = False
        self._menu_press = False
        self.setFixedHeight(round(169 * self._s))
        self._icon_key = None
        self._renderer = lucide_renderer(data.icon if data.icon in SCENE_ICONS else "lightbulb", self)
        self.slider = None
        if data.brightness is not None:
            self.slider = SceneBrightness(data.brightness, self._color, self)
            self.slider.setAccessibleName(f"{data.name}: {localization_manager.t('slider.brightness')}")
            self.slider.sliderMoved.connect(lambda _: self.update())
            self.slider.valueChanged.connect(self._brightness_changed)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFocusPolicy(Qt.StrongFocus)
        # Auto-exclusive is what makes Qt report the accurate RadioButton role
        # ("one of a set"). Its two side effects are handled below: clicking
        # cannot mark the tile (nextCheckState) and arrow keys only move focus
        # (keyPressEvent) instead of applying the scene they land on.
        self.setAutoExclusive(True)
        self.setAccessibleName(f"{data.name} — {data.target_label}")
        self.setAccessibleDescription(data.level)
        self.setToolTip(escape(self.accessibleName()))

    def _brightness_changed(self, value: int) -> None:
        self._data = replace(self._data, level=f"{value}%", brightness=value)
        self.setAccessibleDescription(f"{value}%")
        self.update()

    def nextCheckState(self) -> None:
        """Activating must not mark the tile as current on its own.

        Applying a scene can fail or be superseded, so only the controller marks
        the winner — via set_active() once the scene is actually in use.
        """

    @property
    def scene_id(self) -> str:
        return self._data.scene_id

    @property
    def data(self) -> SceneTileData:
        return self._data

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active == self.isChecked():
            return
        if active:
            self.setChecked(True)
        else:
            # Qt keeps one button of an auto-exclusive group checked, so a plain
            # setChecked(False) is ignored. "No scene in use" is a real state
            # here (power toggled by hand, scene deleted), so lift exclusivity
            # for the moment it takes to clear the mark.
            self.setAutoExclusive(False)
            self.setChecked(False)
            self.setAutoExclusive(True)
        self.update()

    def is_active(self) -> bool:
        return self.isChecked()

    # ── input ─────────────────────────────────────────────────────────
    def _menu_zone(self) -> QRectF:
        width = self._MENU_W * self._s
        return QRectF(self.width() - width - 9 * self._s, 11 * self._s, width, width)

    def hitButton(self, pos: QPoint) -> bool:
        # A stock radio button only considers its indicator and text clickable.
        return self.rect().contains(pos) and (self.slider is None or pos.y() < self.slider.y())

    def mousePressEvent(self, event) -> None:
        # Remember whether the gesture started on the "…" zone so the release
        # can open the menu instead of letting the button emit clicked.
        self._menu_press = event.button() == Qt.LeftButton and self._menu_zone().contains(event.position())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._menu_press and event.button() == Qt.LeftButton:
            self._menu_press = False
            self.setDown(False)
            if self.rect().contains(event.position().toPoint()):
                self.menu_requested.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _menu_anchor(self) -> QPoint:
        """Where a keyboard-opened menu should appear: under the "…" zone."""
        return self.mapToGlobal(self._menu_zone().center().toPoint())

    def keyPressEvent(self, event) -> None:
        # Space is QAbstractButton's own. Enter is added to match the rest of
        # the app, and auto-repeat is ignored so holding a key applies the scene
        # once instead of re-applying it many times per second.
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.isAutoRepeat():
            self.click()
            event.accept()
            return
        # The menu key and Shift+F10 are handled here rather than left to
        # contextMenuEvent: that event is synthesised by the window system, so
        # relying on it alone leaves the menu unreachable wherever the platform
        # does not produce it. The "…" zone is otherwise mouse-only.
        menu_key = event.key() == Qt.Key_Menu
        shift_f10 = event.key() == Qt.Key_F10 and event.modifiers() & Qt.ShiftModifier
        if (menu_key or shift_f10) and not event.isAutoRepeat():
            self.menu_requested.emit(self._menu_anchor())
            event.accept()
            return
        delta = _ARROW_DELTAS.get(event.key())
        if delta is not None:
            # Two things have to be taken over here. An auto-exclusive button
            # answers arrows by *clicking* its neighbour, which would apply every
            # scene arrowed across; and focusNextPrevChild() walks the tab chain,
            # where a radio group counts as a single stop — so it leaves the grid
            # entirely instead of reaching the next tile. The grid knows its own
            # row/column layout, so it performs the move.
            grid = self.parentWidget()
            if grid is not None and hasattr(grid, "focus_neighbour"):
                grid.focus_neighbour(self, *delta)
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        self.menu_requested.emit(event.globalPos())
        event.accept()

    def event(self, ev):
        if ev.type() in (ev.Type.HoverEnter, ev.Type.HoverLeave):
            self._hover = ev.type() == ev.Type.HoverEnter
            self.update()
        return super().event(ev)

    # ── paint ─────────────────────────────────────────────────────────
    def _paint_icon(self, painter: QPainter, rect: QRectF, ink: QColor) -> None:
        dpr = self.devicePixelRatioF()
        size = round(27 * self._s)
        key = (ink.rgba(), size, dpr)
        if key != self._icon_key:
            pixels = round(size * dpr)
            self._glyph = QPixmap(pixels, pixels)
            self._glyph.setDevicePixelRatio(dpr)
            self._glyph.fill(Qt.transparent)
            svg = QPainter(self._glyph)
            self._renderer.render(svg, QRectF(0, 0, size, size))
            svg.setCompositionMode(QPainter.CompositionMode_SourceIn)
            svg.fillRect(0, 0, size, size, ink)
            svg.end()
            self._icon_key = key
        painter.drawPixmap(rect.topLeft() + QPointF(17, 18) * self._s, self._glyph)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        tokens = theme_manager.palette
        dark = theme_manager.is_dark
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        base = QColor("#1b1c21" if dark else "#ffffff")
        ink = _mix(self._color, QColor("white" if dark else "black"), 0.30 if dark else 0.43)
        light = QLinearGradient(rect.topLeft(), rect.bottomRight())
        light.setColorAt(0, _mix(base, self._color, 0.43 if self._hover else 0.33))
        light.setColorAt(1, _mix(base, self._color, 0.12 if self.isDown() else 0.06))
        edge = QColor(255, 255, 255, 25) if dark else QColor(25, 32, 54, 35)
        if self.isChecked():
            edge = ink
        if self.hasFocus():
            edge = qcolor_from_token(tokens["accent_start"])
        painter.setBrush(light)
        painter.setPen(QPen(edge, 2 if self.hasFocus() or self.isChecked() else 1))
        painter.drawRoundedRect(rect, 8, 8)
        self._paint_icon(painter, rect, ink)
        self._paint_marks(painter, ink)
        self._paint_labels(painter)

    def _paint_marks(self, painter: QPainter, ink: QColor) -> None:
        s = self._s
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor_from_token(theme_manager.palette["text"]))
        for offset in (-5, 0, 5):
            painter.drawEllipse(self._menu_zone().center() + QPointF(offset * s, 0), 1.6 * s, 1.6 * s)
        if self.isChecked():
            center = QPointF(self.width() - 29 * s, self.height() - 86 * s)
            painter.setBrush(ink)
            painter.drawEllipse(center, 10 * s, 10 * s)
            mark = Qt.black if ink.lightness() > 145 else Qt.white
            painter.setPen(QPen(mark, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline([center + QPointF(x, y) * s for x, y in ((-4, 0), (-1, 3), (4, -3))])

    def _paint_labels(self, painter: QPainter) -> None:
        s = self._s
        left = round(18 * s)
        width = self.width() - 2 * left
        font = QFont(self.font())
        for bottom, text, weight, size, token in (
            (86, self._data.name, QFont.Weight.DemiBold, 18, "text"),
            (59, self._data.target_label, QFont.Weight.Normal, 14, "text_soft"),
        ):
            font.setPixelSize(max(11, round(size * s)))
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(qcolor_from_token(theme_manager.palette[token]))
            span = width - (round(30 * s) if bottom == 86 and self.isChecked() else 0)
            area = QRectF(left, self.height() - (bottom + 13) * s, span, 26 * s)
            painter.drawText(area, Qt.AlignLeft | Qt.AlignVCenter, painter.fontMetrics().elidedText(
                text, Qt.ElideRight, max(0, span)
            ))
        value = self._data.level if self.slider is None else f"{self.slider.sliderPosition()}%"
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(qcolor_from_token(theme_manager.palette["text"]))
        area = QRectF(left, self.height() - 42 * s, width, 32 * s)
        painter.drawText(area, Qt.AlignRight | Qt.AlignVCenter, value)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.slider is not None:
            s = self._s
            self.slider.setGeometry(round(12 * s), self.height() - round(42 * s),
                                    max(24, self.width() - round(85 * s)), round(32 * s))


class SceneTileGrid(QWidget):
    scene_activated = Signal(str)
    brightness_changed = Signal(str, int)
    scene_menu_requested = Signal(str, QPoint)

    TILE_MIN = 168  # unscaled minimum tile width
    MAX_COLUMNS = 4

    def __init__(self, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._s = max(0.6, float(ui_scale))
        self._tiles: list[SceneTile] = []
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(round(12 * self._s))

    def set_scenes(self, entries: list[SceneTileData], active_id: str = "") -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._tiles = []
        for entry in entries:
            tile = SceneTile(entry, self._s, self)
            tile.set_active(entry.scene_id == active_id)
            tile.clicked.connect(lambda _checked=False, scene_id=entry.scene_id: self.scene_activated.emit(scene_id))
            tile.menu_requested.connect(
                lambda pos, scene_id=entry.scene_id: self.scene_menu_requested.emit(scene_id, pos)
            )
            if tile.slider is not None:
                tile.slider.valueChanged.connect(
                    lambda value, scene_id=entry.scene_id: self.brightness_changed.emit(scene_id, value)
                )
            self._tiles.append(tile)
        self._columns = 0  # force a fresh layout pass
        self._relayout(self._column_count(self.width()))

    def set_active(self, scene_id: str | None) -> None:
        for tile in self._tiles:
            tile.set_active(tile.scene_id == scene_id)

    def tiles(self) -> list[SceneTile]:
        return list(self._tiles)

    def focus_neighbour(self, tile: SceneTile, dx: int, dy: int) -> None:
        """Move keyboard focus one tile across (dx) or one row up/down (dy).

        Wraps at the edges so arrowing never dead-ends or escapes the grid, and
        only moves focus — the scene in use changes on Enter/Space alone.
        """
        if len(self._tiles) < 2 or tile not in self._tiles:
            return
        columns = max(1, self._columns)
        index = self._tiles.index(tile)
        if dy:
            # Walk the tiles of this column only. A flat ±columns step would
            # change column whenever the last row is short: with 5 tiles in 2
            # columns, Up from tile 0 would land on tile 3.
            column = list(range(index % columns, len(self._tiles), columns))
            target = column[(column.index(index) + dy) % len(column)]
        else:
            target = (index + dx) % len(self._tiles)
        self._tiles[target].setFocus(Qt.OtherFocusReason)

    def _column_count(self, width: int) -> int:
        tile_min = self.TILE_MIN * self._s
        gap = self._grid.spacing()
        return max(1, min(self.MAX_COLUMNS, int((width + gap) // (tile_min + gap))))

    def _relayout(self, columns: int) -> None:
        if columns == self._columns and self._grid.count() == len(self._tiles):
            return
        self._columns = columns
        while self._grid.count():
            self._grid.takeAt(0)
        for index, tile in enumerate(self._tiles):
            self._grid.addWidget(tile, index // columns, index % columns)
        for col in range(self.MAX_COLUMNS):
            self._grid.setColumnStretch(col, 1 if col < columns else 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout(self._column_count(self.width()))
