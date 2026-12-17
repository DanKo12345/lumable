from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QPainter
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QMenu, QTabBar, QVBoxLayout, QWidget

from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.widgets import ProfileListDelegate


class ProfileGallery(QListWidget):
    renameRequested = Signal()
    deleteRequested = Signal()

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.applied_name = None
        self._empty = True
        self.setObjectName("profileList")
        self.setViewMode(QListWidget.IconMode)
        self.setMovement(QListWidget.Static)
        self.setResizeMode(QListWidget.Adjust)
        self.setSelectionMode(QListWidget.SingleSelection)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(177)
        self.setGridSize(QSize(300, 204))
        self.setItemDelegate(ProfileListDelegate(self))
        self.setMouseTracking(True)
        self.viewport().setCursor(Qt.PointingHandCursor)
        self.menu = QMenu(self)
        self.rename_action = self.menu.addAction("")
        self.delete_action = self.menu.addAction("")
        self.rename_action.triggered.connect(lambda: self.renameRequested.emit())
        self.delete_action.triggered.connect(lambda: self.deleteRequested.emit())
        self.tabs = QTabBar()
        self.tabs.setObjectName("profileTabs")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(True)
        for _ in range(3):
            self.tabs.addTab("")
        self.tabs.currentChanged.connect(self.filter_items)
        # A refresh clears and inserts all items. Filter once after the batch.
        self._refresh = QTimer(self, singleShot=True)
        self._refresh.timeout.connect(self.filter_items)
        self.model().modelReset.connect(lambda: self._refresh.start())
        self.model().rowsInserted.connect(lambda *_: self._refresh.start())

    def effect_key(self, code):
        return self.host._effect_key_by_code.get(code, "")

    def filter_items(self):
        self._refresh.stop()
        tab = self.tabs.currentIndex()
        counts = [self.count(), 0, 0]
        for row in range(self.count()):
            item = self.item(row)
            group = 2 if item.data(Qt.UserRole).get("preset_key") else 1
            counts[group] += 1
            item.setHidden(tab != 0 and group != tab)
        if self.currentItem() and self.currentItem().isHidden():
            self.setCurrentRow(-1)
        for i, key in enumerate(("all", "mine", "builtin")):
            self.tabs.setTabText(i, f"{self.host._tr('profiles.' + key)}  {counts[i]}")
        self._empty = not counts[tab]
        self.scrollToTop()
        self.viewport().update()

    def reveal_profile(self, name):
        if self.tabs.currentIndex() == 2:
            self.tabs.setCurrentIndex(1)
        self.filter_items()
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.UserRole)["name"] == name:
                self.setCurrentItem(item)
                self.scrollToItem(item)
                break

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._empty:
            with QPainter(self.viewport()) as painter:
                painter.drawText(self.viewport().rect(), Qt.AlignCenter, self.host._tr("profiles.empty"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        area = self.viewport().size()
        # IconMode also reserves one scroll extent when computing its wrap point.
        available = self.width() - 2 * self.verticalScrollBar().sizeHint().width()
        columns = max(1, min(3, available // 245))
        width = max(1, available // columns)
        rows = max(1, min(3, area.height() // 166))
        height = max(160, min(round(width * .69), area.height() // rows))
        size = QSize(width, height)
        if self.gridSize() != size:
            self.setGridSize(size)

    def _menu_for(self, item):
        self.setCurrentItem(item)
        anchor = ProfileListDelegate.action_rect(self.visualItemRect(item)).bottomLeft().toPoint()
        self.menu.popup(self.viewport().mapToGlobal(anchor))

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and event.button() == Qt.LeftButton:
            rect = self.visualItemRect(item)
            if ProfileListDelegate.action_rect(rect).contains(event.position()):
                self._menu_for(item)
                return
            if not ProfileListDelegate.card_rect(rect).contains(event.position()):
                return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        item = self.itemAt(event.pos())
        if item:
            self._menu_for(item)

    def keyPressEvent(self, event):
        item = self.currentItem()
        if item and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not event.isAutoRepeat():
                self.itemClicked.emit(item)
        elif item and event.key() == Qt.Key_Menu:
            self._menu_for(item)
        elif item and event.key() == Qt.Key_F2:
            self.renameRequested.emit()
        elif item and event.key() == Qt.Key_Delete:
            self.deleteRequested.emit()
        else:
            super().keyPressEvent(event)


class ProfileStudio(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setObjectName("profileStudio")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        host.profile_list = ProfileGallery(host)
        self.tools = QHBoxLayout()
        self.tools.setSpacing(2)
        host.import_profiles_button = _icon_action(host, "upload")
        host.export_profiles_button = _icon_action(host, "download")
        host.configs_menu_button = _icon_action(host, "more-horizontal")
        host.configs_reset_menu = QMenu(self)
        host.reset_profiles_action = QAction(self)
        host.configs_reset_menu.addAction(host.reset_profiles_action)
        host.configs_menu_button.clicked.connect(self._show_menu)
        for button in (host.import_profiles_button, host.export_profiles_button, host.configs_menu_button):
            self.tools.addWidget(button)
        self.tools.addSpacing(8)
        host.save_profile_button = host._button("", "ghost")
        host.save_profile_button.set_icon_kind("plus")
        self.tools.addWidget(host.save_profile_button)
        self.header = QHBoxLayout()
        self.header.addWidget(host.profile_list.tabs)
        self.header.addStretch()
        self.header.addLayout(self.tools)
        layout.addLayout(self.header)
        layout.addWidget(Hairline())
        layout.addSpacing(8)
        layout.addWidget(host.profile_list, 1)
        self.relocalize()

    def _show_menu(self):
        button = self.host.configs_menu_button
        self.host.configs_reset_menu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def relocalize(self):
        host = self.host
        host.profile_list.setAccessibleName(host._tr("nav.profiles"))
        host.profile_list.rename_action.setText(host._tr("configs.rename"))
        host.profile_list.delete_action.setText(host._tr("configs.delete"))
        host.profile_list.filter_items()
        host.save_profile_button.setText(host._tr("profiles.new"))
        label_width = host.save_profile_button.fontMetrics().horizontalAdvance(host._tr("profiles.new"))
        host.save_profile_button.setFixedWidth(max(158, label_width + 64))
        for button, key in (
            (host.import_profiles_button, "configs.import_tooltip"),
            (host.export_profiles_button, "configs.export_tooltip"),
            (host.configs_menu_button, "configs.menu"),
        ):
            button.setToolTip(host._tr(key))
            button.setAccessibleName(host._tr(key))
        host.reset_profiles_action.setText(host._tr("configs.menu_reset"))


def _icon_action(host, icon):
    button = host._button("", "ghost")
    button.set_icon_kind(icon)
    button.setIconSize(QSize(17, 17))
    button.setFixedSize(host._sz(38), host._sz(38))
    return button


def build_configs_section(host: PanelHost) -> QWidget:
    host.configs_card = ProfileStudio(host)
    return host.configs_card
