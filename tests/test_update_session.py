import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from app.overlay_controller import OverlayController
from app.update_checker import UpdateInfo
from app.updates import session

INFO = UpdateInfo("0.5.0", "0.5.1-beta", "LumaBLE", "https://example.invalid", "long notes " * 120)


@pytest.fixture
def prompt(monkeypatch, request):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(810, 410)
    param = getattr(request, "param", "en")
    lang, version = param if isinstance(param, tuple) else (param, INFO.latest_version)
    path = Path(__file__).parents[1] / "app" / "i18n" / f"{lang}.json"
    labels = json.loads(path.read_text(encoding="utf-8"))["translations"]
    actions = []
    parent._tr = lambda key, **params: labels[key].format(**params)
    parent._log = lambda msg: None
    parent._update_controller = SimpleNamespace(
        skip_version=actions.append, open_releases_page=lambda: actions.append("manual")
    )
    monkeypatch.setattr(session, "current_distribution", lambda: "portable")
    controller = OverlayController(parent)
    parent.show()
    controller.show_update(replace(INFO, latest_version=version))
    app.processEvents()
    yield controller._update_overlay, parent.findChild(session.UpdateSession), actions
    parent.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("prompt", ["ru", "es", "zh", "en"], indirect=True)
def test_button_layout_and_manual_fallback(prompt):
    overlay, transfer, actions = prompt
    assert transfer.version == INFO.latest_version
    source = overlay.findChild(QPushButton, "updateSource")
    assert "GitHub Releases" in source.text()
    source.click()
    assert actions == ["manual"] and not transfer.timer.isActive()
    actions.clear()
    for state in ("downloading", "ready", "installing", "failed"):
        overlay.transfer(state, 60)
        QApplication.processEvents()
        button = overlay._open_button
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 16
        later = overlay._later_button
        assert later.width() >= later.fontMetrics().horizontalAdvance(later.text()) + 12
        assert button.isEnabled() == (state in {"ready", "failed"})
        assert overlay._progress.isVisible() == (state == "downloading")
        assert overlay._status.geometry().bottom() < button.geometry().top()
    overlay._on_skip()
    assert actions == ["manual"]


def test_cancel_before_download_finishes(prompt, tmp_path, monkeypatch):
    overlay, transfer, _ = prompt
    removed = []
    monkeypatch.setattr(session, "_discard", removed.append)
    transfer.timer.start()
    overlay.transfer("downloading", 45)
    overlay.close_overlay()
    assert transfer.cancel.is_set()
    transfer.events.put(tmp_path)
    transfer.poll()
    assert removed == [tmp_path]
    assert not transfer.committed


def test_handoff_requires_live_child_and_readiness(prompt, tmp_path, monkeypatch):
    overlay, transfer, _ = prompt
    launched = []
    child = SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(session.subprocess, "Popen", lambda command, **kw: launched.append(command) or child)
    transfer.folder = tmp_path
    overlay.transfer("ready")
    overlay._open_button.click()
    assert launched[0][1] == "--apply-update"
    assert launched[0][3:5] == [INFO.latest_version, "portable"]
    transfer.poll()
    assert not transfer.committed
    assert not (tmp_path / "commit").exists()
    (tmp_path / "ready").touch()
    transfer.poll()
    assert transfer.committed
    assert (tmp_path / "commit").is_file()
    assert transfer.host._force_quit_requested


@pytest.mark.parametrize("prompt", [("en", "0.5.1-beta2")], indirect=True)
def test_unsupported_package_tag_opens_the_release_page(prompt):
    overlay, transfer, actions = prompt
    assert transfer is None
    assert "0.5.1" in overlay._version
    overlay._open_button.click()
    assert actions == ["manual"]
