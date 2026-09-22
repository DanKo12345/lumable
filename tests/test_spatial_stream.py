"""The frame two zones share, and the one frame a strip still owes.

Nothing here touches Bluetooth or the screen: these pin what the letterbox does
with frames that arrive faster than they can be taken, with frames from a run
that has ended, and with frames that have been overtaken.
"""

from __future__ import annotations

import dataclasses
import threading
import time

import pytest

from app.spatial_stream import LEFT, RIGHT, LatestOnlyMailbox, SpatialFrame


def _frame(frame_id: int, *, generation: int = 1, left=(10, 20, 30), right=(40, 50, 60), beat: int = 0):
    return SpatialFrame(
        stream_generation=generation,
        frame_id=frame_id,
        captured_at_ns=frame_id * 1_000_000,
        left=left,
        right=right,
        beat_id=beat,
    )


def test_a_frame_carries_a_colour_per_zone_and_cannot_be_edited_in_flight() -> None:
    frame = _frame(1)

    assert frame.colour_for(LEFT) == (10, 20, 30)
    assert frame.colour_for(RIGHT) == (40, 50, 60)
    with pytest.raises(dataclasses.FrozenInstanceError):
        frame.left = (0, 0, 0)
    with pytest.raises(ValueError):
        frame.colour_for("behind")


def test_a_newer_frame_replaces_the_one_still_waiting() -> None:
    """The failure worth naming: a strip that shows every frame it was ever
    given falls further behind the other side with each one."""
    box = LatestOnlyMailbox(generation=1)

    assert box.offer(_frame(1)) is True
    assert box.offer(_frame(2)) is True
    assert box.offer(_frame(3)) is True

    assert box.replaced == 2
    assert box.take().frame_id == 3
    assert box.take() is None, "the letterbox kept more than the newest frame"
    assert box.taken == 1


def test_a_frame_that_was_overtaken_is_never_accepted_again() -> None:
    box = LatestOnlyMailbox(generation=1)
    box.offer(_frame(5))
    box.take()

    assert box.offer(_frame(4)) is False
    assert box.offer(_frame(5)) is False
    assert box.pending is None
    assert box.dropped_stale == 2

    assert box.offer(_frame(6)) is True
    assert box.pending.frame_id == 6


def test_a_frame_from_another_run_is_not_shown_under_this_one() -> None:
    box = LatestOnlyMailbox(generation=2)

    assert box.offer(_frame(9, generation=1)) is False
    assert box.dropped_generation == 1
    assert box.pending is None
    assert box.offer(_frame(1, generation=2)) is True


def test_a_new_run_drops_what_was_waiting_and_starts_the_numbering_again() -> None:
    box = LatestOnlyMailbox(generation=1)
    box.offer(_frame(7))

    box.start_generation(2)

    assert box.pending is None, "a frame from the last arrangement was left waiting"
    assert box.offer(_frame(7)) is False, "the old run's numbering was still in force"
    assert box.offer(_frame(1, generation=2)) is True
    assert box.take().frame_id == 1


def test_a_run_only_ever_moves_forward() -> None:
    """The invariant the letterbox exists for, reached through its own door: a
    run that could be started again would let a frame already shown past come
    back under the same number."""
    box = LatestOnlyMailbox(generation=3)
    box.offer(_frame(100, generation=3))
    box.take()

    assert box.start_generation(3) is False, "the run it is already on started again"
    assert box.start_generation(2) is False, "an older run was allowed to begin"
    assert box.offer(_frame(1, generation=3)) is False, "the old numbering was reopened"
    assert box.offer(_frame(1, generation=2)) is False
    assert box.last_taken is not None and box.last_taken.frame_id == 100

    assert box.start_generation(4) is True
    assert box.last_taken is None, "the last arrangement's frame still looked current"
    assert box.offer(_frame(1, generation=4)) is True


def test_clearing_drops_the_waiting_frame_without_ending_the_run() -> None:
    box = LatestOnlyMailbox(generation=1)
    box.offer(_frame(3))

    box.clear()

    assert box.pending is None
    assert box.offer(_frame(3)) is False, "the cleared frame's number was forgotten"
    assert box.offer(_frame(4)) is True


def test_what_comes_out_never_goes_backwards_while_both_sides_run() -> None:
    """Composing and writing happen on different threads: one fills the
    letterbox while the other empties it."""
    box = LatestOnlyMailbox(generation=1)
    taken: list[int] = []
    stop = threading.Event()

    def compose():
        for frame_id in range(1, 2001):
            box.offer(_frame(frame_id))
        stop.set()

    def write():
        # Bounded and daemonic on purpose: a letterbox that never empties would
        # otherwise spin here for ever, and this test must fail rather than hang.
        deadline = time.monotonic() + 5.0
        while (not stop.is_set() or box.pending is not None) and time.monotonic() < deadline:
            frame = box.take()
            if frame is not None:
                taken.append(frame.frame_id)

    writer = threading.Thread(target=write, daemon=True)
    writer.start()
    compose()
    writer.join(timeout=5)

    assert not writer.is_alive()
    assert taken, "nothing was ever taken"
    assert taken == sorted(taken), f"a frame came out after a newer one: {taken[:20]}"
    assert len(taken) == len(set(taken)), "the same frame came out twice"
    assert taken[-1] == 2000, "the last frame composed was not the last one out"
