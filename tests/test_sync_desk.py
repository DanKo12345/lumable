from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication

from app.capture_regions import REGION_IDS
from app.widgets.ambient_preview import AmbientPreview
from app.widgets.capture_area_selector import CaptureAreaSelector
from app.widgets.sync_controls import SyncLights
from app.widgets.sync_desk import SyncDesk

RED = (237, 34, 20)
BLUE = (20, 54, 230)


@pytest.fixture()
def studio():
    app = QApplication.instance() or QApplication([])
    preview = AmbientPreview()
    area = CaptureAreaSelector({key: key for key in REGION_IDS})
    desk = SyncDesk(preview, area)
    desk.resize(1000, 230)
    desk.show()
    app.processEvents()
    try:
        yield desk, preview, area
    finally:
        desk.close()
        app.processEvents()


def test_source_and_delivery_can_have_opposite_sides(studio):
    desk, preview, _ = studio
    preview.set_zone_layout(True)
    preview.set_zone_source((RED, BLUE))
    preview.set_zone_final((BLUE, RED))
    image = desk.grab().toImage()

    def redder(x):
        color = image.pixelColor(round(x * image.width()), round(.36 * image.height()))
        return color.red() > color.blue()

    assert not redder(.24) and redder(.76)  # wall
    assert redder(.4) and not redder(.6)  # monitor
    preview.clear_final()
    assert preview.light_pair(source=True) == (RED, BLUE)
    assert preview.light_pair(source=False) is None
    assert desk.grab().toImage() != image


def test_manual_preview_does_not_depend_on_capture_or_crop(studio):
    desk, preview, area = studio
    preview.set_colors(RED, BLUE)
    full = desk.grab().toImage()
    area.set_current_region("top", animate=False)
    assert desk.grab().toImage() != full
    desk.set_manual((BLUE, RED))
    manual = desk.grab().toImage()
    preview.clear()
    area.set_current_region("center", animate=False)
    assert desk.grab().toImage() == manual
    desk.set_manual((RED, BLUE))
    assert desk.grab().toImage() != manual
    desk.set_manual(None)
    assert desk.grab().toImage() != manual


def test_capture_only_repaints_monitor_and_identical_samples_do_not_repaint(studio):
    desk, preview, _ = studio
    frames = []

    class Recorder(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Paint:
                frames.append(event.rect())
            return False

    recorder = Recorder()
    desk.installEventFilter(recorder)
    preview.set_final(BLUE)
    QApplication.processEvents()
    assert frames[-1].width() == desk.width()
    frames.clear()
    preview.set_source(RED)
    QApplication.processEvents()
    assert 0 < frames[-1].width() < desk.width() // 2
    frames.clear()
    preview.set_source(RED)
    preview.set_final(BLUE)
    QApplication.processEvents()
    assert not frames


def test_zone_lights_follow_delivery_not_capture(studio):
    lights = SyncLights()
    lights.set_zone_layout(True)

    def dots():
        shot = lights.grab()
        image = shot.toImage()
        ratio = shot.devicePixelRatio()
        return tuple(image.pixelColor(round(x * ratio), round(17 * ratio)).getRgb()[:3] for x in (12, 34))

    idle = dots()
    lights.set_zone_source((RED, BLUE))
    assert dots() == idle
    lights.set_zone_final((BLUE, RED))
    assert dots() == (BLUE, RED)
    lights.set_zone_source((BLUE, BLUE))
    assert dots() == (BLUE, RED)
    lights.set_zone_final((RED, BLUE))
    assert dots() == (RED, BLUE)
    lights.clear_final()
    assert dots() == idle
