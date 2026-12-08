"""The DIY editor: typed durations, the library and its limit, transitions."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from app.diy_effects import MAX_SAVED, MIN_STEP_MS, cycle_seconds
from app.diy_ui_controller import parse_seconds, unique_name
from app.effect_share import decode_effect, encode_effect
from app.feature_gate import invalidate_pro_cache
from app.main_window import MainWindow
from app.storage import validate_diy, validate_diy_saved


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1.5", 1500), ("1,5", 1500), ("0", MIN_STEP_MS), ("-3", MIN_STEP_MS), ("99", 10_000),
     ("nan", None), ("inf", None), ("1e400", None), ("abc", None), ("", None)],
)
def test_a_typed_duration_is_read_or_refused_without_raising(text, expected) -> None:
    assert parse_seconds(text) == expected


def test_an_imported_name_never_takes_an_existing_one() -> None:
    assert unique_name("Party", ["Calm"]) == "Party"
    assert unique_name("Party", ["party", "Party (2)"]) == "Party (3)"
    long = "x" * 40
    assert len(unique_name(long, [long])) <= 40


def test_fade_and_hold_survives_storage_and_sharing() -> None:
    steps = [{"rgb": [255, 0, 0], "duration_ms": 900, "motion": "none"},
             {"rgb": [0, 0, 255], "duration_ms": 900, "motion": "pulse"}]
    assert validate_diy({"steps": steps, "transition": "fade_hold"})["transition"] == "fade_hold"
    decoded = decode_effect(encode_effect({"name": "Dusk", "steps": steps, "transition": "fade_hold", "speed": 40}))
    assert decoded is not None and decoded["transition"] == "fade_hold"


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr("app.feature_gate._local_state", lambda: (True, {}, None))
    invalidate_pro_cache()
    app = QApplication.instance() or QApplication([])
    main = MainWindow()
    errors: list[str] = []
    main._show_error = errors.append
    main.test_errors = errors
    try:
        yield main
    finally:
        main._ble.shutdown()
        main.close()
        app.processEvents()


def _library(count: int) -> list[dict]:
    steps = [{"rgb": [255, 0, 0], "duration_ms": 1000, "motion": "none"},
             {"rgb": [0, 0, 255], "duration_ms": 1000, "motion": "none"}]
    return validate_diy_saved([{"name": f"Effect {n}", "steps": steps} for n in range(count)])


def test_a_full_library_refuses_a_new_effect_instead_of_dropping_an_old_one(window) -> None:
    window._settings["diy_saved"] = _library(MAX_SAVED)
    diy = window._diy_ui

    assert diy._do_save("Brand new") is False
    names = [entry["name"] for entry in window._settings["diy_saved"]]
    assert names == [f"Effect {n}" for n in range(MAX_SAVED)]
    assert window.test_errors, "the user is told why nothing was saved"
    # Saving over an effect that is already there still works.
    assert diy._do_save("Effect 3") is True
    assert len(window._settings["diy_saved"]) == MAX_SAVED


def test_importing_keeps_the_users_own_effect_of_the_same_name(window) -> None:
    window._settings["diy_saved"] = _library(2)
    diy = window._diy_ui
    code = encode_effect({
        "name": "Effect 1",
        "steps": [{"rgb": [0, 255, 0], "duration_ms": 500, "motion": "none"},
                  {"rgb": [255, 255, 0], "duration_ms": 500, "motion": "none"}],
        "transition": "cut",
    })
    diy._apply_import(code)
    saved = {entry["name"]: entry for entry in window._settings["diy_saved"]}
    assert saved["Effect 1"]["steps"][0]["rgb"] == [255, 0, 0]
    assert saved["Effect 1 (2)"]["steps"][0]["rgb"] == [0, 255, 0]


def test_a_nonsense_duration_leaves_the_step_alone(window) -> None:
    diy = window._diy_ui
    step = diy._steps[0]
    before = step["duration_ms"]
    diy._apply_duration_text(step["id"], "nan")
    diy._apply_duration_text(step["id"], "inf")
    assert step["duration_ms"] == before
    diy._apply_duration_text(step["id"], "0")
    assert step["duration_ms"] == MIN_STEP_MS


def test_a_stored_zero_second_step_loads_as_one_that_can_be_seen(window) -> None:
    diy = window._diy_ui
    diy._load_effect({"steps": [{"rgb": [255, 0, 0], "duration_ms": 0}, {"rgb": [0, 0, 255], "duration_ms": 800}]})
    assert [step["duration_ms"] for step in diy._steps] == [MIN_STEP_MS, 800]


def test_choosing_fade_and_hold_plays_and_keeps_it(window) -> None:
    diy = window._diy_ui
    window.diy_transition_segment.set_current("fade_hold", animate=False)
    diy._on_transition_selected(window.diy_transition_segment.current_key())

    effect = diy._build_effect()
    assert all(step.transition_ms > 0 and step.hold_ms > 0 for step in effect.steps)
    assert window._settings["diy"]["transition"] == "fade_hold"


def test_the_playback_hint_says_how_long_a_loop_takes(window) -> None:
    diy = window._diy_ui
    window.diy_speed_slider.setValue(0)
    slow = window.diy_playback_hint.text()
    window.diy_speed_slider.setValue(100)
    fast = window.diy_playback_hint.text()
    assert slow != fast
    assert not window.diy_playback_hint.isHidden()
    assert f"{cycle_seconds(diy._build_effect()):.1f}" in fast
