from __future__ import annotations

from PySide6.QtWidgets import QToolButton, QVBoxLayout, QWidget

from app.panels.types import PanelHost
from app.widgets.ambient_preview import AmbientPreview
from app.widgets.effect_gallery import EffectTitle


def build_software_controls(host: PanelHost) -> QWidget:
    host.software_fx_toggle = QToolButton()
    host.software_fx_toggle.setCheckable(True)
    host.software_fx_combo = EffectTitle(host)
    host.software_fx_speed_slider = host._slider("purple")
    host.software_fx_speed_slider.setRange(0, 100)
    host.software_fx_speed_value = host._pill("30%")
    host.software_fx_preview = AmbientPreview()
    host.software_fx_preview_slot = QWidget()
    host.software_fx_preview_slot.setMaximumHeight(0)
    layout = QVBoxLayout(host.software_fx_preview_slot)
    layout.setContentsMargins(0, 0, 0, host._sz(12))
    host.software_fx_preview.hide()
    layout.addWidget(host.software_fx_preview)
    return host.software_fx_preview_slot
