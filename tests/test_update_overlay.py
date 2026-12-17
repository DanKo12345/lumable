from __future__ import annotations

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QTextEdit, QWidget

from app.widgets.update_overlay import UpdateOverlay, release_notes_plain_text

_LABELS = {
    "title": "Update available",
    "release": "LumaBLE 0.3.5",
    "versions": "Installed 0.3.4 → available 0.3.5-beta",
    "installed": "Installed",
    "available": "Available",
    "current_version": "0.3.4",
    "latest_version": "0.3.5-beta",
    "whats_new": "What's new",
    "notes": "x" * 2000,  # a deliberately huge changelog
    "open": "Open download page",
    "later": "Remind later",
    "skip": "Skip this version",
    "close": "Close",
}


def _overlay(parent: QWidget) -> UpdateOverlay:
    return UpdateOverlay(dict(_LABELS), "0.3.5-beta", parent)


def test_skip_requested_carries_the_exact_version_from_the_window() -> None:
    QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(900, 700)
    overlay = _overlay(parent)
    captured: list[str] = []
    overlay.skip_requested.connect(captured.append)

    overlay._on_skip()

    # The version comes from the window, not from a mutable controller field.
    assert captured == ["0.3.5-beta"]
    parent.deleteLater()


def test_release_notes_are_plain_text_and_length_capped() -> None:
    QApplication.instance() or QApplication([])
    parent = QWidget()
    labels = dict(_LABELS, notes="x" * (UpdateOverlay.NOTES_LIMIT + 10))
    overlay = UpdateOverlay(labels, "0.3.5-beta", parent)
    notes = overlay.findChild(QTextEdit, "updateBody")
    assert notes is not None
    assert notes.isReadOnly() and not notes.acceptRichText()
    assert len(notes.toPlainText()) == UpdateOverlay.NOTES_LIMIT
    parent.deleteLater()


def test_github_html_and_markdown_notes_become_readable_plain_text() -> None:
    notes = """<div align="center">
<h1>Luma Fusion</h1>
<p><strong>Your screen sets the colour. Music gives it a pulse.</strong></p>
<img src="https://example.test/screenshot.png" alt="Screenshot">
</div>

## Added
- **Screen + music.** One lighting experience.
- Full changelog: [CHANGELOG.md](https://example.test/changelog)
"""

    assert release_notes_plain_text(notes) == (
        "Luma Fusion\n\n"
        "Your screen sets the colour. Music gives it a pulse.\n\n"
        "Added\n"
        "• Screen + music. One lighting experience.\n"
        "• Full changelog: CHANGELOG.md"
    )


def test_update_overlay_never_interprets_cleaned_release_notes_as_rich_text() -> None:
    QApplication.instance() or QApplication([])
    parent = QWidget()
    labels = dict(_LABELS)
    labels["notes"] = "<h1>Title</h1><p>Text<br>Next line</p>"
    overlay = UpdateOverlay(labels, "0.3.5-beta", parent)

    notes = overlay.findChild(QTextEdit, "updateBody")
    assert notes is not None
    assert notes.toPlainText() == "Title\nText\nNext line"
    labels["notes"] = "&lt;img src='https://example.invalid'&gt;"
    overlay = UpdateOverlay(labels, "0.3.5-beta", parent)
    notes = overlay.findChild(QTextEdit, "updateBody")
    assert notes.toPlainText() == "<img src='https://example.invalid'>"
    parent.deleteLater()


def test_release_title_is_length_capped() -> None:
    QApplication.instance() or QApplication([])
    parent = QWidget()
    labels = dict(_LABELS)
    labels["release"] = "L" * 400
    overlay = UpdateOverlay(labels, "0.3.5-beta", parent)

    release = overlay.findChild(QLabel, "updateRelease")
    assert release is not None
    assert len(release.text()) <= UpdateOverlay.TITLE_LIMIT + 1
    parent.deleteLater()


def test_short_notes_need_no_scrolling() -> None:
    QApplication.instance() or QApplication([])
    parent = QWidget()
    labels = dict(_LABELS)
    labels["notes"] = "One short line."
    overlay = UpdateOverlay(labels, "0.3.5-beta", parent)

    parent.show()
    overlay.open()
    QApplication.processEvents()
    body = overlay.findChild(QTextEdit, "updateBody")
    assert body.verticalScrollBar().maximum() == 0
    parent.deleteLater()


def test_realistic_release_shows_every_section_and_no_duplicate_title() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(810, 410)
    parent.show()
    labels = dict(
        _LABELS,
        release="LumaBLE 0.4.7 (beta)",
        current_version="0.4.6",
        latest_version="0.4.7-beta",
        current_stage="beta",
        beta="beta",
    )
    labels["notes"] = (
        "## LumaBLE 0.4.7 (beta)\n\n### Added\n\n"
        + "- Check my strip\n" * 50
        + "\n### Changed\n\n- Screen Sync\n\n### Fixed\n\n- Bluetooth\n\nWindows 10/11."
    )
    overlay = UpdateOverlay(labels, "0.4.7-beta", parent)
    overlay.open()
    app.processEvents()
    body = overlay.findChild(QTextEdit, "updateBody")
    assert body.toPlainText().startswith("Added")
    assert "Changed" in body.toPlainText() and "Fixed" in body.toPlainText()
    assert body.toPlainText().endswith("Windows 10/11.")
    assert overlay.findChild(QLabel, "updateRelease").text() == "What's new"
    assert [w.text() for w in overlay.findChildren(QLabel, "updateVersionValue")] == ["0.4.6", "0.4.7"]
    assert [w.text() for w in overlay.findChildren(QLabel, "updateStage")] == ["Beta", "Beta"]
    assert body.verticalScrollBar().maximum() > 0
    body.verticalScrollBar().setValue(body.verticalScrollBar().maximum())
    assert body.horizontalScrollBar().maximum() == 0
    parent.deleteLater()


def test_stable_target_does_not_inherit_the_installed_beta_label() -> None:
    QApplication.instance() or QApplication([])
    parent = QWidget()
    labels = dict(_LABELS, current_stage="beta", latest_version="0.3.5")
    overlay = UpdateOverlay(labels, "0.3.5", parent)
    assert [w.text() for w in overlay.findChildren(QLabel, "updateStage")] == ["Beta"]
    parent.deleteLater()


def test_short_window_keeps_header_and_actions_inside_panel() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(860, 420)
    parent.show()
    overlay = _overlay(parent)
    overlay.open()
    start = overlay._panel_anim.startValue()
    assert start.y() + overlay._panel.height() <= overlay.height()
    QTest.qWait(240)

    panel = overlay._panel
    assert panel.height() <= parent.height() - 24
    assert panel.geometry().top() >= 0
    assert panel.geometry().bottom() < overlay.height()
    for name in ("updateClose", "updateLaterButton", "updateOpenButton", "updateSkipLink"):
        widget = overlay.findChild(QWidget, name)
        assert widget is not None
        top_left = widget.mapTo(panel, widget.rect().topLeft())
        bottom_right = widget.mapTo(panel, widget.rect().bottomRight())
        assert top_left.y() >= 0
        assert bottom_right.y() < panel.height()

    parent.resize(1000, 700)
    app.processEvents()
    assert panel.height() == overlay._preferred_height
    overlay.close_overlay()
    parent.deleteLater()
    app.processEvents()
