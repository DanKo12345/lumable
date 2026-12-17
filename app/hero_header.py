from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QSizePolicy, QWidget

from app.constants import (
    MODE_BUTTON_HEIGHT,
    MODE_BUTTON_MIN_WIDTH,
    MODE_ROW_SPACING,
)
from app.quick_modes import QUICK_MODES
from app.widgets import AuthorSignatureMark, LiquidButton
from app.widgets.settings_studio import SettingsCombo
from app.widgets.studio_action import StudioAction


def build_brand(host) -> QWidget:
    """App name and licence shortcut above the strip controls."""
    wrap = QWidget()
    wrap.setObjectName("brandBlock")
    top = QHBoxLayout(wrap)
    top.setContentsMargins(6, 4, 6, 2)
    top.setSpacing(7)
    logo = QLabel()
    logo.setPixmap(QIcon(str(Path(__file__).parent / "assets" / "icon.png")).pixmap(28, 28))
    top.addWidget(logo, 0, Qt.AlignVCenter)
    host.hero_title = QLabel(host._tr("hero.title"))
    host.hero_title.setObjectName("heroTitle")
    host.hero_title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    host.hero_signature = AuthorSignatureMark(lambda: host._theme_tokens)
    host.hero_signature.clicked.connect(host._show_license_overlay)
    top.addWidget(host.hero_title, 0, Qt.AlignVCenter)
    top.addStretch(1)
    top.addWidget(host.hero_signature, 0, Qt.AlignVCenter)
    return wrap


class QuickModeRow(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self._expanded = False
        self._show_icons = False
        self._folded: set[LiquidButton] = set()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(MODE_BUTTON_HEIGHT + 7)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 7, 0, 0)
        self.row.setSpacing(MODE_ROW_SPACING)
        self.menu = QMenu(self)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        height = self._host._sz(62) if expanded else MODE_BUTTON_HEIGHT
        self.setFixedHeight(height + 7)
        for mode in QUICK_MODES:
            button = self._host._mode_buttons[mode.key]
            button.setFixedHeight(height)
            button.set_tile_detail(mode.accent, f"{mode.brightness}%" if expanded else "")
        self.refresh()

    def _set_icons(self, show: bool) -> None:
        if self._show_icons == show:
            return
        self._show_icons = show
        icons = {"chill": "sunrise", "gaming": "orbit", "night": "moon", "rainbow": "color"}
        for key, button in self._host._mode_buttons.items():
            button.set_icon_kind(icons[key] if show else "")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.refresh()

    def refresh(self) -> None:
        host = self._host
        if not hasattr(host, "save_quick_mode_button"):
            return
        built_in = list(host._mode_buttons.values())
        custom = host._custom_mode_buttons[:len(host._custom_quick_modes)]
        buttons = [*built_in, *custom]
        widths = []
        for button in buttons:
            padding = 34 if button in custom else 20
            width = max(MODE_BUTTON_MIN_WIDTH, button.fontMetrics().horizontalAdvance(button.text()) + padding)
            widths.append(width)

        remaining = self.width() - host.save_quick_mode_button.width()
        visible_count = len(buttons)
        required = sum(widths) + MODE_ROW_SPACING * visible_count
        # Keep shortcuts visible before spending room on decorative icons.
        self._set_icons(self._expanded and required + 32 * len(built_in) <= remaining)
        if self._show_icons:
            for index in range(len(built_in)):
                widths[index] += 32
                required += 32
        if required > remaining:
            remaining -= self.more_button.width() + MODE_ROW_SPACING
            while visible_count and required > remaining:
                visible_count -= 1
                required -= widths[visible_count] + MODE_ROW_SPACING

        tiles = min(visible_count, len(built_in))
        if self._expanded and tiles:
            extra = max(0, remaining - required) // tiles
            for index in range(tiles):
                widths[index] += extra
        for button, width in zip(buttons, widths, strict=True):
            button.setFixedWidth(width)
        visible = set(buttons[:visible_count])
        self._folded = set(buttons[visible_count:])
        for button in [*built_in, *host._custom_mode_buttons]:
            button.setVisible(button in visible)
        more = host._tr("mode.more")
        self.more_button.setToolTip(more)
        self.more_button.setAccessibleName(more)
        self.more_button.setVisible(bool(self._folded))
        # Widths apply immediately; don't leave the previous x positions until
        # the next event-loop turn when a shortcut folds or changes its name.
        self.row.activate()

    def show_more(self) -> None:
        host = self._host
        self.menu.clear()
        for key, button in host._mode_buttons.items():
            if button in self._folded:
                action = self.menu.addAction(button.text().replace("&", "&&"))
                action.setEnabled(button.isEnabled())
                action.setCheckable(True)
                action.setChecked(key == host._active_mode_key)
                action.triggered.connect(lambda _checked=False, key=key: host._activate_quick_mode(key))
        removable = []
        for index, button in enumerate(host._custom_mode_buttons):
            if button not in self._folded:
                continue
            name = button.toolTip().replace("&", "&&")
            action = self.menu.addAction(name)
            action.setEnabled(button.isEnabled())
            action.setCheckable(True)
            action.setChecked(host._custom_quick_modes[index].get("key") == host._active_mode_key)
            action.triggered.connect(lambda _checked=False, slot=index: host._activate_custom_quick_mode(slot))
            removable.append((index, name))
        if removable:
            self.menu.addSeparator()
            remove = self.menu.addMenu(host._tr("mode.remove_shortcut"))
            for index, name in removable:
                action = remove.addAction(name)
                action.triggered.connect(lambda _checked=False, slot=index: host._delete_custom_quick_mode(slot))
        if not self.menu.isEmpty():
            self.menu.popup(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))


def build_mode_row(host) -> QuickModeRow:
    host.quick_modes_row = QuickModeRow(host)
    mode_row = host.quick_modes_row.row
    host._mode_buttons: dict[str, LiquidButton] = {}
    host._custom_mode_buttons: list[LiquidButton] = []
    for mode in QUICK_MODES:
        button = host._button(host._tr(f"mode.{mode.key}"), "mode")
        _prepare_mode_button(button)
        button.clicked.connect(lambda _checked=False, key=mode.key: host._activate_quick_mode(key))
        host._mode_buttons[mode.key] = button
        mode_row.addWidget(button)
    for index in range(4):
        button = host._button("", "mode")
        _prepare_mode_button(button)
        button.hide()
        button.clicked.connect(lambda _checked=False, slot=index: host._activate_custom_quick_mode(slot))
        button.set_embedded_action("x", lambda slot=index: host._delete_custom_quick_mode(slot))
        host._custom_mode_buttons.append(button)
        mode_row.addWidget(button)
    more_button = host._button("", "ghost")
    more_button.set_icon_kind("more-horizontal")
    more_button.setFixedSize(MODE_BUTTON_HEIGHT, MODE_BUTTON_HEIGHT)
    more_button.clicked.connect(host.quick_modes_row.show_more)
    more_button.hide()
    host.quick_modes_row.more_button = more_button
    mode_row.addWidget(more_button)
    host.save_quick_mode_button = host._button("", "ghost")
    host.save_quick_mode_button.set_icon_kind("plus")
    host.save_quick_mode_button.setFixedSize(MODE_BUTTON_HEIGHT, MODE_BUTTON_HEIGHT)
    host.save_quick_mode_button.clicked.connect(host._save_custom_quick_mode)
    mode_row.addWidget(host.save_quick_mode_button)
    mode_row.addStretch(1)
    return host.quick_modes_row


def _prepare_mode_button(button: LiquidButton) -> None:
    button.setMinimumHeight(MODE_BUTTON_HEIGHT)
    button.setMaximumHeight(MODE_BUTTON_HEIGHT)
    button.setMinimumWidth(MODE_BUTTON_MIN_WIDTH)
    button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    font = button.font()
    font.setPointSize(9)
    font.setWeight(QFont.Weight.DemiBold)
    button.setFont(font)


def build_chrome_controls(host) -> None:
    """Create the overview controls before applying translations and preferences."""
    host.language_combo = SettingsCombo(host)
    host.performance_combo = SettingsCombo(host)
    host.motion_combo = SettingsCombo(host)

    host.about_button = StudioAction(host._tr("settings.about"))
    host.about_button.clicked.connect(host._show_about_overlay)

    # Moving a licence to another computer. A named action rather than a link
    # somebody finds afterwards: the slot is spent the moment a machine is wiped
    # without it, and nothing can hand it back after that.
    host.transfer_license_button = StudioAction(host._tr("transfer.action"))
    host.transfer_license_button.clicked.connect(host._show_license_transfer)
