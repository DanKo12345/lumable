"""Shared header and content for inline editors on Studio pages."""

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.panels.list_rows import Hairline
from app.widgets.timer_studio import StudioLabel


class StudioSection(QWidget):
    def __init__(self, title: str, subtitle: str = "", *, icon: str):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(4, 6, 4, 8)
        column.setSpacing(8)
        column.addWidget(Hairline())
        self.header_layout = QHBoxLayout()
        self.title_label = StudioLabel(title, icon=icon, title=True)
        self.header_layout.addWidget(self.title_label, 1)
        column.addLayout(self.header_layout)
        self.subtitle_label = None
        if subtitle:
            self.subtitle_label = QLabel(subtitle)
            self.subtitle_label.setObjectName("cardSubtitle")
            self.subtitle_label.setWordWrap(True)
            column.addWidget(self.subtitle_label)
        self.content_layout = QVBoxLayout()
        self.content_layout.setSpacing(10)
        column.addLayout(self.content_layout)
