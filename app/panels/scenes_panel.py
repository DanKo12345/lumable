from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.panels.empty_state import empty_state
from app.panels.groups_panel import build_groups_section
from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.widgets import ColorSwatch, SceneTileGrid, StaticPopupComboBox
from app.widgets.scene_tile_grid import SCENE_ICONS
from app.widgets.themed_line_edit import ThemedLineEdit


def _light_summary(host: PanelHost, dialog: bool = False) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(10)
    dot = ColorSwatch(lambda: host._theme_tokens, flat=True)
    dot.setFixedSize(21, 21)
    dot.setCursor(Qt.ArrowCursor)
    row.addWidget(dot)
    info = QLabel()
    info.setObjectName("sceneReadout")
    if dialog:
        host.editor_swatch, host.editor_readout = dot, info
    else:
        host.scene_swatch, host.scene_readout = dot, info
        host.scene_current = QLabel()
        host.scene_current.setTextFormat(Qt.PlainText)
        host.scene_current.setObjectName("sceneFormHeading")
        host.scene_current.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        host.scene_current.hide()
        row.addWidget(host.scene_current, 1)
    row.addWidget(info)
    return row


class _SceneTargetCombo(StaticPopupComboBox):
    """Keep the popup inside the compact editor even for long group names."""

    def _popup_size(self) -> QSize:
        return QSize(self.width(), super()._popup_size().height())


def _scene_editor(host: PanelHost) -> QDialog:
    dialog = QDialog(host, Qt.Dialog | Qt.FramelessWindowHint)
    dialog.setAttribute(Qt.WA_TranslucentBackground)
    dialog.setObjectName("sceneEditor")
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(0, 0, 0, 0)
    frame = QFrame()
    frame.setObjectName("sceneForm")
    outer.addWidget(frame)
    form = QVBoxLayout(frame)
    form.setContentsMargins(24, 20, 24, 20)
    form.setSpacing(10)
    host.scenes_create_heading = QLabel(host._tr("scenes.create_section"))
    host.scenes_create_heading.setObjectName("sceneDialogTitle")
    form.addWidget(host.scenes_create_heading)
    summary = _light_summary(host, dialog=True)
    summary.addStretch()
    form.addLayout(summary)
    form.addSpacing(2)
    host.scene_name_label = QLabel()
    host.scene_name_label.setObjectName("sliderLabel")
    form.addWidget(host.scene_name_label)
    host.scenes_name_field = ThemedLineEdit()
    host.scenes_name_field.setMaxLength(40)
    host.scene_name_label.setBuddy(host.scenes_name_field)
    form.addWidget(host.scenes_name_field)

    host.scene_icons = QButtonGroup(dialog)
    icons = QHBoxLayout()
    icons.setSpacing(6)
    for index, key in enumerate(SCENE_ICONS):
        button = host._button("", "ghost")
        button.set_icon_kind(key)
        button.setFixedSize(42, 42)
        button.setCheckable(True)
        button.setAutoDefault(False)
        button.toggled.connect(lambda checked, b=button: b.set_role("accent_soft" if checked else "ghost"))
        host.scene_icons.addButton(button, index)
        icons.addWidget(button)
    form.addLayout(icons)
    host.scenes_target_label = QLabel(host._tr("scenes.target_label"))
    host.scenes_target_label.setObjectName("sliderLabel")
    host.scenes_target_combo = _SceneTargetCombo(lambda: host._theme_tokens, lambda: host._is_dark)
    host.scenes_target_combo.setMaxVisibleItems(4)
    host.scenes_target_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    host.scenes_target_label.setBuddy(host.scenes_target_combo)
    form.addWidget(host.scenes_target_label)
    form.addWidget(host.scenes_target_combo)
    form.addSpacing(7)
    actions = QHBoxLayout()
    actions.addStretch()
    host.scene_cancel = QPushButton()
    host.scene_cancel.setAutoDefault(False)
    host.scene_cancel.clicked.connect(dialog.reject)
    host.scenes_save_button = QPushButton(host._tr("scenes.save"))
    host.scenes_save_button.setObjectName("sceneSave")
    host.scenes_save_button.setDefault(True)
    host.scenes_save_button.setEnabled(False)
    for button in (host.scene_cancel, host.scenes_save_button):
        button.setCursor(Qt.PointingHandCursor)
        button.setMinimumHeight(40)
        actions.addWidget(button)
    form.addLayout(actions)
    dialog.setFixedWidth(442)
    return dialog


def build_scenes_section(host: PanelHost) -> QWidget:
    host.scenes_card = QWidget()
    host.scenes_card.setObjectName("sceneStudio")
    layout = QVBoxLayout(host.scenes_card)
    layout.setContentsMargins(0, 6, 0, 12)
    layout.setSpacing(host._sz(20))

    header = _light_summary(host)
    header.addStretch(1)
    host.groups_toggle = host._button(host._tr("groups.title"), "ghost")
    host.groups_toggle.set_icon_kind("combine")
    host.groups_toggle.setCheckable(True)
    host.groups_toggle.setFixedWidth(host._sz(166))
    header.addWidget(host.groups_toggle)
    host.new_scene_button = host._button(host._tr("scenes.create_section"), "ghost")
    host.new_scene_button.set_icon_kind("plus")
    host.new_scene_button.setFixedWidth(host._sz(174))
    header.addWidget(host.new_scene_button)
    layout.addLayout(header)
    layout.addWidget(Hairline())
    groups = build_groups_section(host)
    groups.hide()
    host.groups_toggle.toggled.connect(groups.setVisible)
    host.groups_toggle.toggled.connect(
        lambda opened: host.groups_toggle.set_role("accent_soft" if opened else "ghost")
    )
    layout.addWidget(groups)

    host.scenes_saved_heading = QLabel(host._tr("scenes.saved_section"))
    host.scenes_saved_heading.setObjectName("sceneLibraryTitle")
    layout.addWidget(host.scenes_saved_heading)
    host.scenes_grid = SceneTileGrid(getattr(host, "_ui_scale", 1.0))
    layout.addWidget(host.scenes_grid)
    host.scenes_empty_state, host.scenes_empty_label = empty_state(
        host, "layers-3", "#78a7ff", host._tr("scenes.empty")
    )
    layout.addWidget(host.scenes_empty_state)
    host.scene_editor = _scene_editor(host)
    return host.scenes_card
