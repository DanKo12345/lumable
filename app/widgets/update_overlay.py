from __future__ import annotations

import re

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.theme import qcolor_from_token, theme_manager
from app.widgets.animation_helpers import play_or_complete
from app.widgets.clickable_label import ClickableLabel
from app.widgets.release_notes import ReleaseNotes, release_notes_plain_text
from app.widgets.studio_action import StudioAction
from app.widgets.studio_dialog import StudioPanel
from app.widgets.studio_dialog import close_button as studio_close


class _UpdateBadge(QWidget):
    """Compact icon tile for the update header."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(36, 36)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        start = qcolor_from_token(theme_manager.palette["accent_start"])
        end = qcolor_from_token(theme_manager.palette["accent_end"])

        tile = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        tile_path = QPainterPath()
        tile_path.addRoundedRect(tile, 10.0, 10.0)
        tint = QColor(start)
        tint.setAlpha(42 if theme_manager.is_dark else 28)
        painter.setPen(Qt.NoPen)
        painter.fillPath(tile_path, tint)
        outline = QColor(start)
        outline.setAlpha(72 if theme_manager.is_dark else 54)
        painter.setPen(QPen(outline, 1.0))
        painter.drawPath(tile_path)

        pen = QPen(end, 2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        # Download glyph: a downward arrow over a short tray line.
        painter.drawLine(QPointF(cx, cy - 6.5), QPointF(cx, cy + 3.0))
        head = QPainterPath()
        head.moveTo(cx - 4.5, cy - 0.5)
        head.lineTo(cx, cy + 4.5)
        head.lineTo(cx + 4.5, cy - 0.5)
        painter.drawPath(head)
        painter.drawLine(QPointF(cx - 5.5, cy + 7.5), QPointF(cx + 5.5, cy + 7.5))


class UpdateOverlay(QWidget):
    """Quiet, modern 'update available' pop-up shown at most once per version."""

    update_requested = Signal()
    manual_requested = Signal()
    skip_requested = Signal(str)
    closed = Signal()

    # Bound work on external data, not the visible portion of a normal release.
    TITLE_LIMIT = 140
    NOTES_LIMIT = 65536
    MAX_PREFERRED_HEIGHT = 640
    MIN_FITTED_HEIGHT = 300
    PARENT_MARGIN = 12

    def __init__(self, labels: dict[str, str], version: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self._version = str(version)
        self._labels = labels
        self._state = "offered"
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
        layout.addWidget(self._panel, 0, Qt.AlignCenter)
        layout.addStretch(1)

        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(24, 20, 24, 18)
        panel_layout.setSpacing(11)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(_UpdateBadge(self._panel), 0, Qt.AlignVCenter)
        title = QLabel(labels["title"], self._panel)
        title.setObjectName("updateTitle")
        header.addWidget(title, 1, Qt.AlignVCenter)
        self._close_button = studio_close(self.close_overlay)
        self._close_button.setObjectName("updateClose")
        header.addWidget(self._close_button, 0, Qt.AlignVCenter)
        panel_layout.addLayout(header)

        current = labels.get("current_version", "").strip()
        latest = (labels.get("latest_version") or self._version).strip()
        if current:
            panel_layout.addWidget(self._versions(current, latest))
        else:
            versions = QLabel(labels.get("versions", latest), self._panel)
            versions.setObjectName("updateVersionValue")
            versions.setTextFormat(Qt.PlainText)
            panel_layout.addWidget(versions)

        release = labels.get("release", "").strip()
        notes = release_notes_plain_text(labels.get("notes", "")[:self.NOTES_LIMIT])
        # GitHub releases often repeat the same title in the first Markdown heading.
        first, _, rest = notes.partition("\n")
        if first.casefold() == release.casefold():
            notes = rest.lstrip()
        if re.fullmatch(r"LumaBLE\s+v?\d+(?:\.\d+)+(?:\s*\(beta\)|-beta)?", release, re.I):
            release = ""
        if release or notes or labels.get("source"):
            title_text = release or labels.get("whats_new", "What's new")
            if len(title_text) > self.TITLE_LIMIT:
                title_text = title_text[:self.TITLE_LIMIT].rstrip() + "…"
            heading = QHBoxLayout()
            section = QLabel(title_text if release or notes else "", self._panel)
            section.setObjectName("updateRelease")
            section.setTextFormat(Qt.PlainText)
            section.setWordWrap(True)
            heading.addWidget(section, 1)
            if labels.get("source"):
                source = QPushButton(labels["source"] + "  \u2197", self._panel)
                source.setObjectName("updateSource")
                source.setFlat(True)
                source.setCursor(Qt.PointingHandCursor)
                source.setAccessibleName(labels["source"])
                source.clicked.connect(self.manual_requested)
                heading.addWidget(source)
            panel_layout.addLayout(heading)

        if notes:
            notes_card = QFrame(self._panel)
            notes_card.setObjectName("updateNotesCard")
            notes_layout = QVBoxLayout(notes_card)
            notes_layout.setContentsMargins(15, 11, 6, 11)
            notes_layout.addWidget(ReleaseNotes(notes, labels, notes_card))
            panel_layout.addWidget(notes_card, 1)
        else:
            panel_layout.addStretch(1)

        self._status = QLabel(self._panel)
        self._status.setObjectName("updateSectionTitle")
        self._status.setWordWrap(True)
        self._status.hide()
        panel_layout.addWidget(self._status)
        self._progress = QProgressBar(self._panel)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(5)
        self._progress.hide()
        panel_layout.addWidget(self._progress)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        later_button = StudioAction(labels["later"], role="ghost", parent=self._panel)
        later_button.setObjectName("updateLaterButton")
        later_button.clicked.connect(self.close_overlay)
        open_button = StudioAction(labels["open"], role="accent", parent=self._panel)
        open_button.setObjectName("updateOpenButton")
        open_button.clicked.connect(self._on_update)
        actions.addStretch(1)
        actions.addWidget(later_button)
        actions.addWidget(open_button)
        panel_layout.addLayout(actions)

        skip_link = ClickableLabel(labels["skip"], self._panel)
        skip_link.setObjectName("updateSkipLink")
        skip_link.setAlignment(Qt.AlignCenter)
        skip_link.setCursor(Qt.PointingHandCursor)
        skip_link.setAccessibleName(labels["skip"])
        skip_link.clicked.connect(self._on_skip)
        panel_layout.addWidget(skip_link, 0, Qt.AlignHCenter)
        self._skip_link = skip_link
        self._open_button = open_button
        self._later_button = later_button
        self._preferred_height = min(self.MAX_PREFERRED_HEIGHT, 354 + 20 * (len(notes) // 75 + notes.count("\n")))
        self._fit_to_parent()

    def _versions(self, current: str, latest: str) -> QFrame:
        card = QFrame(self._panel)
        card.setObjectName("updateVersionCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(22)

        def column(caption: str, version: str, stage: str = "") -> None:
            number, _, suffix = version.partition("-")
            stage = suffix or stage
            group = QVBoxLayout()
            group.setSpacing(2)
            label = QLabel(caption, card)
            label.setObjectName("updateVersionCaption")
            group.addWidget(label)
            row = QHBoxLayout()
            row.setSpacing(8)
            value = QLabel(number, card)
            value.setTextFormat(Qt.PlainText)
            value.setObjectName("updateVersionValue")
            row.addWidget(value)
            if stage:
                if stage.casefold() == "beta":
                    stage = self._labels.get("beta", "beta").capitalize()
                badge = QLabel(stage, card)
                badge.setObjectName("updateStage")
                badge.setTextFormat(Qt.PlainText)
                row.addWidget(badge, 0, Qt.AlignVCenter)
            row.addStretch(1)
            group.addLayout(row)
            layout.addLayout(group, 1)

        column(self._labels.get("installed", "Installed"), current, self._labels.get("current_stage", ""))
        arrow = QLabel("\u2192", card)
        arrow.setObjectName("updateVersionArrow")
        layout.addWidget(arrow, 0, Qt.AlignCenter)
        column(self._labels.get("available", "Available"), latest)
        return card

    def _on_update(self) -> None:
        self.update_requested.emit()
        if "download" not in self._labels:
            self.close_overlay()

    def transfer(self, state: str, percent: int = 0) -> None:
        self._state = state
        downloading = state == "downloading"
        installing = state == "installing"
        labels = self._labels
        text = labels[state]
        if downloading:
            text = f"{text}  {percent}%"
        self._status.setText(text)
        self._status.show()
        self._progress.setVisible(downloading)
        self._progress.setValue(percent)
        if state == "failed":
            self._skip_link.setText(labels["manual"])
            self._skip_link.setAccessibleName(labels["manual"])
        self._skip_link.setVisible(state == "failed")
        self._open_button.setEnabled(not downloading and not installing)
        action = {"ready": "restart", "failed": "retry", "installing": "restart"}.get(state, "download")
        self._open_button.setText(labels[action])
        self._later_button.setText(labels["cancel" if downloading else "later"])
        self._later_button.setEnabled(not installing)
        self._close_button.setEnabled(not installing)

    def _on_skip(self) -> None:
        if self._state == "failed":
            self.manual_requested.emit()
            return
        if self._state != "offered":
            return
        # Carry the exact version the window was built for — never re-read it
        # later from a controller field that may have changed.
        self.skip_requested.emit(self._version)
        self.close_overlay()

    def open(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self.show()
        self.raise_()
        self.setFocus(Qt.PopupFocusReason)
        self._start_open_animation()

    def _start_open_animation(self) -> None:
        self._fit_to_parent()
        self.layout().activate()
        end_pos = self._panel.pos()
        room = max(0, self.height() - self._panel.height() - end_pos.y())
        start_pos = end_pos + QPoint(0, min(14, room))
        self._panel.move(start_pos)
        self._opacity_effect.setOpacity(0.0)

        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(170)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)

        self._panel_anim = QPropertyAnimation(self._panel, b"pos", self)
        self._panel_anim.setDuration(210)
        self._panel_anim.setStartValue(start_pos)
        self._panel_anim.setEndValue(end_pos)
        self._panel_anim.setEasingCurve(QEasingCurve.OutCubic)

        play_or_complete(self._fade_anim)
        play_or_complete(self._panel_anim)

    def close_overlay(self) -> None:
        if self._state == "installing":
            return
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

    def _fit_to_parent(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            target = self._preferred_height
        else:
            available = parent.height() - (self.PARENT_MARGIN * 2)
            target = min(self._preferred_height, max(self.MIN_FITTED_HEIGHT, available))
        width = min(620, parent.width() - 2 * self.PARENT_MARGIN) if parent else 620
        self._panel.setFixedSize(max(0, width), target)

    def _apply_style(self) -> None:
        palette = theme_manager.palette
        self.setStyleSheet(
            f"""
            #updateTitle {{
                color: {palette["text"]};
                font-size: 18px;
                font-weight: 800;
            }}
            #updateRelease {{
                color: {palette["text"]};
                font-size: 13px;
                font-weight: 700;
            }}
            #updateVersionCard, #updateNotesCard {{
                background: {palette["field"]};
                border: 1px solid {palette["field_border"]};
                border-radius: 8px;
            }}
            #updateVersionCaption {{
                color: {palette["muted"]};
                font-size: 12px;
                font-weight: 600;
            }}
            #updateVersionValue {{
                color: {palette["text"]};
                font-size: 17px;
                font-weight: 700;
            }}
            #updateStage {{
                color: {"#bed8ff" if theme_manager.is_dark else "#23548b"};
                background: {"rgba(106, 165, 255, 0.15)" if theme_manager.is_dark else "rgba(58, 124, 214, 0.10)"};
                font-size: 11px;
                font-weight: 600;
                border-radius: 5px;
                padding: 2px 6px;
            }}
            #updateVersionArrow {{
                color: {palette["muted"]};
                font-size: 21px;
                font-weight: 600;
            }}
            #updateSectionTitle {{
                color: {palette["text"]};
                font-size: 11px;
                font-weight: 700;
            }}
            #updateBody {{
                color: {palette["text_soft"]};
                font-family: "Segoe UI";
                font-size: 13px;
                font-weight: 400;
                padding: 0;
                background: transparent;
                border: none;
            }}
            #updateSource {{
                color: {palette["muted"]};
                font-size: 12px;
                background: transparent;
                border: none;
                padding: 2px;
            }}
            #updateSource:hover, #updateSource:focus {{
                color: {palette["text"]};
                text-decoration: underline;
            }}
            #updateSkipLink {{
                color: {palette["muted"]};
                font-size: 11px;
                font-weight: 600;
                padding: 3px 8px;
            }}
            #updateSkipLink:hover {{
                color: {palette["text_soft"]};
                text-decoration: underline;
            }}
            QProgressBar {{
                background: {palette["field"]};
                border: none;
                border-radius: 2px;
            }}
            QProgressBar::chunk {{
                background: {palette["accent_start"]};
                border-radius: 2px;
            }}
            """
        )
