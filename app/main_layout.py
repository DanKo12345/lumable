from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from app.constants import BODY_SPACING, COMPACT_SIDEBAR_HEIGHT, ROOT_MARGINS, SECTION_SPACING
from app.hero_header import build_brand, build_chrome_controls, build_mode_row
from app.panels import (
    build_ambient_section,
    build_app_triggers_section,
    build_automation_bridge_section,
    build_automations_section,
    build_color_section,
    build_configs_section,
    build_effects_section,
    build_music_section,
    build_scenes_section,
    build_schedule_section,
    build_timers_section,
)
from app.panels.settings_panel import SettingsPanel
from app.widgets import AccentPreview, LiquidButton
from app.widgets.license_status_banner import LicenseStatusBanner
from app.widgets.strip_remote import StripRemote


def _build_settings_page(host):
    build_chrome_controls(host)
    host.license_status_banner = LicenseStatusBanner(host._tr, host._recheck_license)
    host.settings_panel = SettingsPanel(host)
    return host.settings_panel


# Navigation sections: key, i18n label key, and the section builders shown on
# that page. Frequent tasks each get their own item; "settings" holds the
# rarely-touched setup (device, schedule, app settings, diagnostics).
_NAV_SECTIONS = (
    ("color", "nav.color", (build_color_section,)),
    ("scenes", "nav.scenes", (build_scenes_section,)),
    ("effects", "nav.effects", (build_effects_section,)),
    ("ambient", "nav.ambient", (build_ambient_section,)),
    ("music", "nav.music", (build_music_section,)),
    ("profiles", "nav.profiles", (build_configs_section,)),
    ("schedule", "nav.schedule", (build_timers_section, build_schedule_section)),
    (
        "automations",
        "nav.automations",
        (
            build_automations_section,
            build_automation_bridge_section,
            build_app_triggers_section,
        ),
    ),
    ("settings", "nav.settings", (_build_settings_page,)),
)

_NAV_ICONS = {
    "color": "color",
    "scenes": "layers-3",
    "effects": "effects",
    "ambient": "monitor",
    "music": "audio-lines",
    "profiles": "configs",
    "schedule": "calendar",
    "automations": "workflow",
    "settings": "settings",
}


class _CurrentPageStack(QStackedWidget):
    """Size the stack from the visible page, never from a wider hidden page."""

    def __init__(self) -> None:
        super().__init__()
        self.currentChanged.connect(lambda _index: self.updateGeometry())

    def sizeHint(self) -> QSize:
        page = self.currentWidget()
        if page is None:
            return QSize(0, 0)
        hint = page.sizeHint()
        return QSize(0, hint.height())

    def hasHeightForWidth(self) -> bool:
        # Qt would ask QStackedLayout for the tallest of *all* pages.
        # Account for wrapping on the current page in minimumSizeHint instead.
        return False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        page = self.currentWidget()
        if page is None:
            return QSize(0, 0)
        height = page.minimumSizeHint().height()
        if page.hasHeightForWidth() and self.width() > 0:
            height = max(height, page.heightForWidth(self.width()))
        return QSize(0, height)


class _CenteredContent(QWidget):
    """Fill the available width up to a cap, then centre the content."""

    def __init__(self, content: QWidget, maximum_width: int) -> None:
        super().__init__()
        self._content = content
        self._maximum_width = maximum_width
        content.setParent(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = min(self.width(), self._maximum_width)
        left = max(0, (self.width() - width) // 2)
        self._content.setGeometry(left, 0, width, self.height())


def build_main_layout(host) -> QWidget:
    """App shell: a full-height sidebar on the left, content filling the rest."""
    root = QWidget()
    root.setObjectName("rootWidget")
    root_layout = QHBoxLayout(root)
    root_layout.setContentsMargins(*(host._sz(m) for m in ROOT_MARGINS))
    root_layout.setSpacing(host._sz(BODY_SPACING))

    _build_sections(host)
    root_layout.addWidget(_build_sidebar(host), 0)

    separator = QFrame()
    separator.setObjectName("navSeparator")
    separator.setFrameShape(QFrame.VLine)
    separator.setFixedWidth(1)
    root_layout.addWidget(separator)

    root_layout.addWidget(_build_main_area(host), 1)

    select_section(host, "color")
    return root


def select_section(host, key: str) -> None:
    """Switch the visible section page and update nav button states."""
    for nav_key, button in host._nav_buttons.items():
        # Flat nav item: active = subtle highlight + left accent bar; inactive =
        # near-transparent. No glossy pill.
        button.set_role("nav_active" if nav_key == key else "nav")
    page = host._nav_pages.get(key)
    if hasattr(host, "settings_panel"):
        host.settings_panel.home()
    if page is not None:
        host._section_stack.setCurrentWidget(page)
    if hasattr(host, "_content_grid"):
        _arrange_header(host, key)
        if host._is_connected:
            host._set_power_caption()
    body_scroll = getattr(host, "body_scroll", None)
    if body_scroll is not None:
        body_scroll.verticalScrollBar().setValue(0)
    sync_preview_density(host)
    _reveal_nav_item(host, key)
    # The music card listens and draws only while its page is the one shown.
    music_ui = getattr(host, "_music_ui", None)
    if music_ui is not None:
        music_ui.note_section_changed(key)


def sync_preview_density(host, *, animate: bool = True) -> None:
    preview = getattr(host, "preview", None)
    if preview is None:
        return
    tall_color_page = host._section_stack.currentWidget() is host._nav_pages["color"] and host.height() >= COMPACT_SIDEBAR_HEIGHT
    preview.set_compact(not tall_color_page, animate=animate)
    if hasattr(host, "automations_rules_list"):
        host.automations_rules_list.fit_height(host.height())
    if hasattr(host, "desk_preview"):
        height = min(host._sz(264), max(host._sz(130), host.height() - host._sz(550)))
        host.desk_preview.setFixedHeight(height)


def _reveal_nav_item(host, key: str) -> None:
    """Scroll the rail so the item that is now current can be seen.

    The rail scrolls on a short window, so a section opened from anywhere other than
    its own button — restoring the last section on start-up, the status card jumping
    to Settings — can leave the highlight above or below the visible part of the list.
    The page would then be the right one while the sidebar showed a different item as
    current.

    Deferred by a zero timer because on the first pass the rail has not been laid out
    yet, and scrolling against geometry that is still all zeroes does nothing. The
    scroll area is passed as the timer's context object, so a window closed in that
    one turn of the event loop cancels this instead of reaching a deleted widget.
    """
    button = host._nav_buttons.get(key)
    nav_scroll = getattr(host, "nav_scroll", None)
    if button is None or nav_scroll is None or key == "settings":
        return
    QTimer.singleShot(0, nav_scroll, lambda: nav_scroll.ensureWidgetVisible(button))


def _on_status_clicked(host) -> None:
    # Disconnected → start a controller search right away; connected → open the
    # device card so the user can manage/disconnect.
    select_section(host, "settings")
    host.settings_panel.open_detail("devices")
    if not getattr(host, "_is_connected", False):
        host._ble_events.connect_or_scan()


def _build_sections(host) -> None:
    host._section_stack = _CurrentPageStack()
    # A stacked widget's size hint is the largest of *all* its pages. Keeping
    # the default horizontal policy made a hidden wide page force the scroll
    # canvas wider than its viewport, clipping the visible card on laptops.
    host._section_stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
    host._nav_buttons = {}
    host._nav_pages = {}

    for key, label_key, builders in _NAV_SECTIONS:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(host._sz(SECTION_SPACING))
        if key not in ("profiles", "schedule"):
            page_layout.setAlignment(Qt.AlignTop)
        for builder in builders:
            page_layout.addWidget(builder(host))
        if key not in ("profiles", "schedule"):
            page_layout.addStretch(1)
        host._section_stack.addWidget(page)
        host._nav_pages[key] = page

        button = LiquidButton(host._tr(label_key), role="nav")
        button.setMinimumHeight(host._sz(44))
        button.set_icon_kind(_NAV_ICONS[key])
        button.setIconSize(QSize(host._sz(18), host._sz(18)))
        button.clicked.connect(lambda _checked=False, k=key: select_section(host, k))
        host._nav_buttons[key] = button


def _build_sidebar(host) -> QWidget:
    side = QWidget()
    side.setObjectName("sideBar")
    side.setFixedWidth(host._sz(216))
    column = QVBoxLayout(side)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(host._sz(8))

    column.addWidget(build_brand(host))
    host.strip_remote = StripRemote(host, lambda: _on_status_clicked(host))
    column.addWidget(host.strip_remote)
    column.addSpacing(host._sz(2))

    # Only the section list scrolls. Keep both the remote and Settings reachable.
    nav_container = QWidget()
    nav_container.setObjectName("navList")
    nav_layout = QVBoxLayout(nav_container)
    nav_layout.setContentsMargins(0, 0, 0, 0)
    nav_layout.setSpacing(host._sz(4))
    for key, button in host._nav_buttons.items():
        if key == "settings":
            continue
        if key in ("ambient", "profiles"):
            divider = QFrame()
            divider.setObjectName("navSeparator")
            divider.setFixedHeight(1)
            nav_layout.addSpacing(host._sz(7))
            nav_layout.addWidget(divider)
            nav_layout.addSpacing(host._sz(7))
        nav_layout.addWidget(button)
    nav_layout.addStretch(1)

    host.nav_scroll = QScrollArea()
    host.nav_scroll.setObjectName("navScroll")
    host.nav_scroll.setWidgetResizable(True)
    host.nav_scroll.setFrameShape(QFrame.NoFrame)
    host.nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    host.nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    host.nav_scroll.setAttribute(Qt.WA_TranslucentBackground)
    host.nav_scroll.setStyleSheet("#navScroll, #navScroll > QWidget > QWidget { background: transparent; }")
    host.nav_scroll.setWidget(nav_container)
    host.nav_scroll.viewport().setAutoFillBackground(False)
    column.addWidget(host.nav_scroll, 1)

    column.addWidget(host._nav_buttons["settings"])
    return side


def _arrange_header(host, key: str) -> None:
    # Keep one set of shortcuts and one focus chain, even when changing pages.
    studio = key in ("color", "scenes", "effects", "ambient", "music", "profiles", "schedule", "automations", "settings")
    if studio:
        host.studio_title.setText(host._tr("nav.schedule" if key == "schedule" else f"{key}.title"))
    if host._studio_header.isHidden() == (not studio):
        return
    host._studio_header.setVisible(studio)
    host._aurora.set_neutral(studio)
    host.preview.setVisible(not studio)
    host._content_grid.removeWidget(host.quick_modes_row)
    host._content_grid.addWidget(host.quick_modes_row, 3 if studio else 1, 0, 1, 2 if studio else 1)
    host.quick_modes_row.set_expanded(studio)


def _build_main_area(host) -> QWidget:
    main = QWidget()
    main.setObjectName("mainArea")
    outer = QHBoxLayout(main)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    # A single capped column keeps the top bar, hero light and content cards at
    # exactly the same width so they line up — the live-light bar no longer
    # stretches wider than the section card below it.
    column = QWidget()
    column.setObjectName("contentColumn")
    column.setMinimumWidth(0)
    column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    layout = QGridLayout(column)
    host._content_grid = layout
    layout.setColumnStretch(0, 1)
    layout.setRowStretch(2, 1)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(host._sz(10))

    # Hero "live light": the big bar that glows the current strip colour.
    host.preview = AccentPreview()
    host.preview.set_compact(False, animate=False)
    layout.addWidget(host.preview, 0, 0, 1, 2)
    host._studio_header = QWidget()
    header = QHBoxLayout(host._studio_header)
    header.setContentsMargins(host._sz(8), 0, host._sz(6), 0)
    host.studio_title = QLabel()
    host.studio_title.setObjectName("studioTitle")
    header.addWidget(host.studio_title, 1)
    host._studio_header.setMinimumHeight(host._sz(42))
    host._studio_header.hide()
    layout.addWidget(host._studio_header, 1, 0)
    layout.addWidget(build_mode_row(host), 1, 0)
    layout.addWidget(_build_body_scroll(host), 2, 0, 1, 2)

    # The wrapper gives the column all available room up to its cap. A plain
    # AlignHCenter made Qt use only the content's sizeHint, producing a narrow
    # card and a large empty area on wide windows.
    outer.addWidget(_CenteredContent(column, host._sz(1120)), 1)
    return main


def _build_body_scroll(host) -> QScrollArea:
    host.body_scroll = QScrollArea()
    host.body_scroll.setWidgetResizable(True)
    host.body_scroll.setFrameShape(QFrame.NoFrame)
    host.body_scroll.setObjectName("bodyScroll")
    host.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    host.body_canvas = QWidget()
    host.body_canvas.setObjectName("bodyCanvas")
    host.body_canvas.setMinimumWidth(0)
    host.body_scroll.setWidget(host.body_canvas)

    canvas_layout = QVBoxLayout(host.body_canvas)
    # Keep the cards clear of the actual styled scrollbar, rather than relying
    # on a magic pixel value. This remains balanced across Windows DPI scales
    # and screen sizes.
    scrollbar_width = host.body_scroll.style().pixelMetric(
        QStyle.PixelMetric.PM_ScrollBarExtent,
        None,
        host.body_scroll.verticalScrollBar(),
    )
    # QScrollArea already reserves the native scrollbar extent. Keep only a
    # small visual breath here; the old double reservation made every card look
    # clipped and shorter than the live-light header above it.
    right_gutter = max(host._sz(8), scrollbar_width // 3)
    canvas_layout.setContentsMargins(0, 0, right_gutter, 0)
    canvas_layout.setSpacing(0)
    # Cap the section to the same width as the content column so it lines up with
    # the hero light and never overflows the scroll horizontally.
    host._section_stack.setMaximumWidth(host._sz(1120))
    host._section_stack.setMinimumWidth(0)
    canvas_layout.addWidget(host._section_stack)
    return host.body_scroll
