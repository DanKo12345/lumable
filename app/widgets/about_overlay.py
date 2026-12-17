from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from app.theme import theme_manager
from app.widgets.animation_helpers import play_or_complete
from app.widgets.studio_action import StudioAction
from app.widgets.studio_dialog import StudioPanel, close_button

ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"


class AboutOverlay(QWidget):
    closed = Signal()
    guideRequested = Signal()

    def __init__(self, labels: dict[str, str], parent: QWidget | None = None, *, controllers=()) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self._labels = labels
        self._fade_anim: QPropertyAnimation | None = None
        self._panel_anim: QPropertyAnimation | None = None
        if parent is not None:
            self.setGeometry(parent.rect())
        self._apply_style()

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        self._panel = StudioPanel(self)
        self._panel.setFixedWidth(620)
        self._panel.setMinimumHeight(300)
        layout.addWidget(self._panel, 0, Qt.AlignCenter)
        layout.addStretch(1)

        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(24, 20, 24, 18)
        panel_layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        header.setContentsMargins(0, 0, 0, 2)
        icon_label = QLabel(self._panel)
        icon = QIcon(str(ICON_PATH))
        icon_label.setPixmap(icon.pixmap(52, 52))
        icon_label.setFixedSize(56, 56)
        icon_label.setAlignment(Qt.AlignCenter)
        header.addWidget(icon_label)

        title_stack = QVBoxLayout()
        title_stack.setSpacing(3)
        title = QLabel(labels["title"], self._panel)
        title.setObjectName("aboutTitle")
        meta = QLabel(labels["meta"], self._panel)
        meta.setObjectName("aboutMuted")
        title_stack.addWidget(title)
        title_stack.addWidget(meta)
        meta.setObjectName("aboutEditionPro" if "Pro" in labels["meta"] else "aboutMuted")
        header.addLayout(title_stack)
        header.addStretch(1)
        header.addWidget(close_button(self.close_overlay))
        panel_layout.addLayout(header)

        scroll = QScrollArea(self._panel)
        self._scroll = scroll
        scroll.setObjectName("aboutScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        # No minimum height: on a short window it must yield space so the pinned
        # footer buttons never get pushed off the bottom of the panel.
        content = QWidget(scroll)
        content.setObjectName("aboutScrollContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 8)
        content_layout.setSpacing(14)
        if labels.get("supported_text"):
            content_layout.addWidget(
                self._section(content, labels.get("supported_title", ""), labels["supported_text"])
            )
            for entry in controllers:
                content_layout.addWidget(self._controller_row(entry, labels.get("experimental", "")))
        content_layout.addWidget(self._section(content, labels["author_title"], labels["author_text"]))
        content_layout.addWidget(self._section(content, labels["privacy_title"], labels["privacy_text"]))
        content_layout.addWidget(self._section(content, labels["components_title"], labels["components_text"]))
        content_layout.addStretch(1)
        scroll.setWidget(content)
        panel_layout.addWidget(scroll, 1)

        ok_row = QHBoxLayout()
        ok_row.setContentsMargins(0, 4, 0, 0)
        guide_button = StudioAction(labels.get("guide", ""), "circle-play")
        guide_button.clicked.connect(self._request_guide)
        self._guide_button = guide_button
        ok_row.addWidget(guide_button, 0, Qt.AlignLeft | Qt.AlignVCenter)
        ok_row.addStretch(1)
        ok_button = StudioAction(labels["ok"], "check", accent=True)
        ok_button.setMinimumWidth(94)
        ok_button.clicked.connect(self.close_overlay)
        self._ok_button = ok_button
        ok_row.addWidget(ok_button, 0, Qt.AlignRight | Qt.AlignVCenter)
        panel_layout.addLayout(ok_row)

    def _request_guide(self) -> None:
        self.guideRequested.emit()
        self.close_overlay()

    @staticmethod
    def _controller_row(entry, experimental):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)
        name = QLabel(entry["name"])
        name.setObjectName("aboutFamily")
        name.setFixedWidth(162)
        name.setWordWrap(True)
        layout.addWidget(name, 0, Qt.AlignTop)
        aliases = QLabel(entry.get("aliases", ""))
        aliases.setObjectName("aboutBody")
        aliases.setWordWrap(True)
        layout.addWidget(aliases, 1)
        if entry.get("experimental"):
            badge = QLabel(experimental)
            badge.setObjectName("deviceExperimentalBadge")
            layout.addWidget(badge, 0, Qt.AlignTop)
        return row

    def _section(self, parent: QWidget, title_text: str, body_text: str) -> QFrame:
        section = QFrame(parent)
        section.setObjectName("aboutSection")
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 12, 10, 0)
        layout.setSpacing(7)
        title = QLabel(title_text, section)
        title.setObjectName("aboutSectionTitle")
        title.setMinimumHeight(20)
        body = QLabel(body_text, section)
        body.setObjectName("aboutBody")
        body.setWordWrap(True)
        body.setTextFormat(Qt.RichText)
        lines = body_text.replace("&", "&amp;").replace("<", "&lt;").split("\n")
        html = "<br>".join(lines)
        body.setText(f"<div style='line-height: 145%;'>{html}</div>")
        body.setContentsMargins(0, 2, 0, 0)
        layout.addWidget(title)
        layout.addWidget(body)
        return section

    def open(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self._fit_to_parent()
        self.show()
        self.raise_()
        self.setFocus(Qt.PopupFocusReason)
        self._start_open_animation()

    def _fit_to_parent(self) -> None:
        # Cap the panel to the window so the pinned footer buttons can't fall
        # off-screen on a short window; the middle scroll absorbs the rest.
        parent = self.parentWidget()
        if parent is None:
            return
        self._panel.setMaximumHeight(max(self._panel.minimumHeight(), min(620, parent.height() - 24)))

    def _start_open_animation(self) -> None:
        self.layout().activate()
        end_pos = self._panel.pos()
        self._panel.move(end_pos + QPoint(0, 14))
        self._opacity_effect.setOpacity(0.0)

        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(170)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)

        self._panel_anim = QPropertyAnimation(self._panel, b"pos", self)
        self._panel_anim.setDuration(210)
        self._panel_anim.setStartValue(end_pos + QPoint(0, 14))
        self._panel_anim.setEndValue(end_pos)
        self._panel_anim.setEasingCurve(QEasingCurve.OutCubic)

        play_or_complete(self._fade_anim)
        play_or_complete(self._panel_anim)

    def close_overlay(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 44 if theme_manager.is_dark else 26))
        painter.drawRect(self.rect())

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_overlay()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() in {QEvent.Type.Resize, QEvent.Type.Move}:
            parent = self.parentWidget()
            if parent is not None:
                self.setGeometry(parent.rect())
                self._fit_to_parent()
        return super().eventFilter(watched, event)

    def _apply_style(self) -> None:
        palette = theme_manager.palette
        self.setStyleSheet(
            f"""
            #aboutTitle {{
                color: {palette["text"]};
                font-size: 22px;
                font-weight: 800;
            }}
            #aboutMuted {{
                color: {palette["muted"]};
                font-size: 12px;
                font-weight: 600;
            }}
            #aboutEditionPro {{
                color: {"#f0c060" if theme_manager.is_dark else "#845708"};
                font-size: 13px;
                font-weight: 600;
            }}
            #aboutSection {{
                background: transparent;
                border-top: 1px solid {palette["field_border"]};
            }}
            #aboutSectionTitle, #aboutFamily {{
                color: {palette["text"]};
                font-size: 16px;
                font-weight: 600;
            }}
            #aboutFamily {{ font-size: 13px; }}
            #aboutBody {{
                color: {palette["text_soft"]};
                font-size: 13px;
                font-weight: 400;
            }}
            #aboutScroll, #aboutScroll > QWidget, #aboutScrollContent {{
                background: transparent;
                border: none;
            }}
            """
        )
