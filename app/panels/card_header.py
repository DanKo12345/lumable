from __future__ import annotations

from PySide6.QtCore import Qt

from app.panels.types import PanelHost
from app.widgets.clickable_label import ClickableLabel


def pro_badge(host: PanelHost, tooltip_key: str) -> ClickableLabel:
    badge = ClickableLabel("Pro")
    badge.setObjectName("proBadge")
    badge.setCursor(Qt.PointingHandCursor)
    badge.setToolTip(host._tr(tooltip_key))
    badge.clicked.connect(host._show_license_overlay)
    badge.hide()
    return badge
