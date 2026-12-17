from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QToolTip

from app.localization import localization_manager
from app.widgets.profile_art import profile_cover
from app.widgets.sync_controls import _font, _icon, _ink


class ProfileListDelegate(QStyledItemDelegate):
    """The focus ring follows keyboard navigation. Only an applied card gets a check."""

    GAP = 7
    FOOTER = 60

    def sizeHint(self, option, index):
        return self.parent().gridSize()

    @classmethod
    def card_rect(cls, rect):
        return QRectF(rect).adjusted(cls.GAP, cls.GAP, -cls.GAP, -cls.GAP)

    @classmethod
    def action_rect(cls, rect):
        card = cls.card_rect(rect)
        return QRectF(card.right() - 42, card.bottom() - cls.FOOTER / 2 - 18, 36, 36)

    def _mode(self, profile):
        code = profile["effect_code"]
        key = self.parent().effect_key(code)
        if not profile["power"]:
            return "power", localization_manager.t("schedule.off"), key
        if not code:
            return "color", localization_manager.t("nav.color"), key
        name = localization_manager.effect_name(key) if key else localization_manager.t("profile.mode_effect")
        return "zap", name, key

    def helpEvent(self, event, view, option, index):
        profile = index.data(Qt.UserRole)
        if self.action_rect(option.rect).contains(event.pos()):
            label = localization_manager.t("configs.menu")
        else:
            _, label, _ = self._mode(profile)
            color = profile["color"]
            detail = f"{profile['speed']}%" if profile["effect_code"] else QColor(
                color["r"], color["g"], color["b"]
            ).name().upper()
            label = f"{index.data()} · {label} · {detail} · {profile['brightness']}%"
            schedule = profile.get("schedule") or {}
            if schedule.get("enabled"):
                label += f" · {schedule['on_time']}–{schedule['off_time']}"
        QToolTip.showText(event.globalPos(), label, view)
        return True

    def paint(self, painter, option, index):
        view = self.parent()
        profile = index.data(Qt.UserRole)
        icon, mode, key = self._mode(profile)
        active = profile["name"] == view.applied_name
        highlighted = option.state & (QStyle.State_MouseOver | QStyle.State_HasFocus)
        card = self.card_rect(option.rect)
        face = card.adjusted(0, 0, 0, -self.FOOTER)
        path = QPainterPath()
        path.addRoundedRect(card, 8, 8)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.fillPath(path, _ink("surface_soft"))
        if active or highlighted:
            tint = _ink("accent_start")
            tint.setAlpha(38 if active else 18)
            painter.fillPath(path, tint)
        painter.setClipPath(path, Qt.IntersectClip)
        painter.drawPixmap(face.toRect(), profile_cover(profile, key))
        if active:
            painter.setBrush(QColor("#de142233"))
            painter.setPen(QPen(QColor("#78ffffff"), 1))
            painter.drawEllipse(QRectF(face.left() + 10, face.top() + 10, 23, 23))
            _icon(painter, "check", face.left() + 14, face.top() + 21.5, 15, QColor("#cbe5ff"))

        menu = self.action_rect(option.rect)
        y = face.bottom()
        left = card.left() + 15
        muted = _ink("text_soft")
        _icon(painter, "more-horizontal", menu.left() + 9, menu.center().y(), 18, muted)
        painter.setFont(_font(view, 13))
        level = f"{profile['brightness']}%"
        level_width = painter.fontMetrics().horizontalAdvance(level)
        level_rect = QRectF(menu.left() - level_width - 5, y, level_width + 1, self.FOOTER)
        painter.setPen(muted)
        painter.drawText(level_rect, Qt.AlignCenter, level)
        width = level_rect.left() - left - 10
        if (profile.get("schedule") or {}).get("enabled"):
            width -= 20
            _icon(painter, "clock-3", left + width + 4, y + 20, 15, muted)
        font = _font(view, 15)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(_ink())
        title = painter.fontMetrics().elidedText(index.data(), Qt.ElideRight, int(width))
        painter.drawText(QRectF(left, y + 7, width, 24), Qt.AlignVCenter, title)

        _icon(painter, icon, left, y + 42, 15, muted)
        painter.setFont(_font(view, 12))
        painter.setPen(muted)
        mode = painter.fontMetrics().elidedText(mode, Qt.ElideRight, int(width - 20))
        painter.drawText(QRectF(left + 20, y + 32, width - 20, 20), Qt.AlignVCenter, mode)
        painter.setClipping(False)
        edge = _ink("accent_start" if active or highlighted else "surface_border")
        painter.setPen(QPen(edge, 1.5 if option.state & QStyle.State_HasFocus else 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        painter.restore()
