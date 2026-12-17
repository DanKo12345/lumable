from __future__ import annotations

import re
import tomllib
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.app_info import (
    APP_AUTHOR,
    APP_AUTHOR_SIGNATURE,
    APP_CHECKOUT_URL,
    APP_RELEASES_URL,
    APP_UPDATE_URL,
    APP_VERSION,
)
from app.crash_logging import _build_exception_report, _display_path
from app.hero_header import build_brand
from app.widgets import AuthorSignatureMark


def test_author_metadata_is_consistent() -> None:
    assert APP_AUTHOR == "dollza"
    assert APP_AUTHOR_SIGNATURE == "by dollza"
    assert APP_UPDATE_URL == "https://api.github.com/repos/DanKo12345/lumable/releases"
    assert APP_RELEASES_URL == "https://github.com/DanKo12345/lumable/releases"
    assert APP_CHECKOUT_URL == "https://rgb-controller-dollza.lemonsqueezy.com/checkout/buy/53482924-7a40-488a-adff-e59bb7a58eac"


def test_window_icon_asset_exists() -> None:
    icon_path = Path(__file__).resolve().parents[1] / "app" / "assets" / "icon.ico"

    assert icon_path.exists()
    assert icon_path.stat().st_size > 0


def test_release_version_is_consistent_across_build_metadata() -> None:
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    installer = (root / "installer" / "LumaBLE.iss").read_text(encoding="utf-8")
    version_info = (root / "build" / "version_info.txt").read_text(encoding="utf-8")
    readme = (root / "README.md").read_text(encoding="utf-8")
    localized_readmes = {
        "ru": (root / "README.ru.md").read_text(encoding="utf-8"),
        "es": (root / "README.es.md").read_text(encoding="utf-8"),
        "zh": (root / "README.zh.md").read_text(encoding="utf-8"),
    }

    assert project["project"]["version"] == APP_VERSION
    assert f'#define MyAppVersion "{APP_VERSION}"' in installer
    assert "AppVersion={#MyAppVersion}" in installer.splitlines()
    assert "VersionInfoVersion={#MyAppVersion}" in installer.splitlines()
    assert f"StringStruct('FileVersion', '{APP_VERSION}')" in version_info
    assert f"StringStruct('ProductVersion', '{APP_VERSION}')" in version_info

    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    published = re.search(r"^## \[([\d.]+)\] - \d{4}-\d{2}-\d{2}$", changelog, re.MULTILINE)
    assert published is not None, "changelog should name the most recent published release"
    published_version = published[1]
    assert f"Download LumaBLE {published_version} beta for Windows" in readme
    assert f"Download_for_Windows-{published_version}_beta" in readme
    assert f"Current release: `{published_version} beta`" in readme
    assert f"Версия: `{published_version} beta`" in localized_readmes["ru"]
    assert f"Versión: `{published_version} beta`" in localized_readmes["es"]
    assert f"版本：`{published_version} beta`" in localized_readmes["zh"]


def test_author_signature_mark_uses_shared_signature() -> None:
    app = QApplication.instance() or QApplication([])
    mark = AuthorSignatureMark(lambda: {"muted": "rgba(255,255,255,0.5)", "text": "#ffffff"})

    assert APP_AUTHOR_SIGNATURE == "by dollza"
    mark.set_edition("Free", "Current app edition")
    assert mark.edition_label.text() == "Free"
    assert not hasattr(mark, "version_label")
    assert mark.sizeHint().width() >= 40
    assert mark.sizeHint().height() >= 28
    assert mark.layout().contentsMargins().left() == 0
    assert mark.layout().contentsMargins().top() == 0
    assert mark.edition_label.alignment() == Qt.AlignCenter
    app.processEvents()


def test_brand_edition_is_centered_at_the_end_of_the_row() -> None:
    app = QApplication.instance() or QApplication([])

    class Host:
        _theme_tokens = {"muted": "#888888", "text": "#ffffff"}

        @staticmethod
        def _tr(key: str) -> str:
            return {"hero.title": "LumaBLE", "hero.subtitle": "Bluetooth lighting"}[key]

        @staticmethod
        def _show_license_overlay() -> None:
            return None

    host = Host()
    brand = build_brand(host)
    top = brand.layout()

    title = top.indexOf(host.hero_title)
    badge = top.indexOf(host.hero_signature)
    assert title >= 0 and badge == top.count() - 1
    assert top.itemAt(title + 1).spacerItem() is not None
    assert top.itemAt(title).alignment() & Qt.AlignVCenter
    assert top.itemAt(badge).alignment() & Qt.AlignVCenter
    app.processEvents()


def test_crash_report_contains_author_metadata() -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError as error:
        report = _build_exception_report(type(error), error, error.__traceback__, context="test")

    assert "Application: LumaBLE" in report
    assert "Author: dollza" in report
    assert "Copyright" not in report


def test_crash_report_paths_are_home_relative(monkeypatch) -> None:
    class FakeHomePath:
        @staticmethod
        def home():
            return "C:\\Users\\ExampleUser"

    monkeypatch.setattr("app.crash_logging.Path", FakeHomePath)

    assert _display_path("C:\\Users\\ExampleUser\\Documents\\New project") == "~\\Documents\\New project"
