"""One screen frame with a colour per zone, and the frame a strip still owes.

A plain RGB strip shows one colour at a time. Two strips can show two, so the
one on the left follows the left of the picture and the one on the right follows
the right. Both colours are taken from the *same* captured frame and carry its
number, because sides that show different moments do not read as one light.

What lives here knows nothing about Bluetooth, Qt or the screen: a frame, and the
letterbox each strip has. A letterbox holds at most one frame — the newest one
that strip has not been given yet. Frames are composed faster than a strip can
accept them, and a frame that has been overtaken is of no use: showing it late is
exactly how the two sides drift apart. So a newer frame replaces the waiting one
instead of queuing behind it, and what was overtaken is counted, not shown.

Two numbers travel with a frame, and they answer different questions.
``stream_generation`` says which run of the spatial mode it belongs to: a frame
from before the mode was restarted, or before the strips changed sides, is not a
late frame but a frame from another arrangement. ``frame_id`` orders the frames
within one such run. Whether a particular strip is still the same connection is
not asked here — that belongs to whoever writes to it.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

RGB = tuple[int, int, int]

LEFT = "left"
RIGHT = "right"
ROLES: tuple[str, ...] = (LEFT, RIGHT)


@dataclass(frozen=True)
class SpatialFrame:
    """One composed moment: what each zone should show, and when it was taken.

    Frozen: a frame may be waiting in one letterbox while another strip is
    already being written from it, and a frame edited in flight would put two
    different pictures on the two sides under one number.
    """

    stream_generation: int
    frame_id: int
    captured_at_ns: int
    left: RGB
    right: RGB
    beat_id: int = 0

    def colour_for(self, role: str) -> RGB:
        if role == LEFT:
            return self.left
        if role == RIGHT:
            return self.right
        raise ValueError(f"Unknown zone role: {role!r}")


class LatestOnlyMailbox:
    """The one frame a single strip still has to be given.

    Filled by whoever composes frames and emptied by whoever writes to that
    strip. One letterbox per strip: a slow strip keeps its own overtaken frames
    to itself, and a healthy one is never made to wait behind it.

    Safe to fill and empty from different threads — composing happens on one and
    writing on another — with a lock held only long enough to swap a reference.
    """

    def __init__(self, generation: int = 0) -> None:
        self._lock = threading.Lock()
        self._generation = int(generation)
        self._pending: SpatialFrame | None = None
        self._last_accepted_id = 0
        self._last_taken: SpatialFrame | None = None
        # Counted for the metrics the spatial mode reports per strip.
        self.replaced = 0
        self.dropped_stale = 0
        self.dropped_generation = 0
        self.taken = 0

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def pending(self) -> SpatialFrame | None:
        with self._lock:
            return self._pending

    @property
    def last_taken(self) -> SpatialFrame | None:
        with self._lock:
            return self._last_taken

    def offer(self, frame: SpatialFrame) -> bool:
        """Leave ``frame`` for this strip. True when it is the one now waiting."""
        with self._lock:
            if frame.stream_generation != self._generation:
                # Another arrangement of the room, or another run of the mode.
                self.dropped_generation += 1
                return False
            if frame.frame_id <= self._last_accepted_id:
                # Overtaken or repeated: this strip has already been offered a
                # newer picture, and an older one must never follow it.
                self.dropped_stale += 1
                return False
            if self._pending is not None:
                self.replaced += 1
            self._pending = frame
            self._last_accepted_id = frame.frame_id
            return True

    def take(self) -> SpatialFrame | None:
        """The waiting frame, if any. The letterbox is empty afterwards."""
        with self._lock:
            frame = self._pending
            self._pending = None
            if frame is not None:
                self.taken += 1
                self._last_taken = frame
            return frame

    def clear(self) -> None:
        """Forget what is waiting: nothing of this run is worth showing now."""
        with self._lock:
            self._pending = None

    def start_generation(self, generation: int) -> bool:
        """A new run of the spatial mode, or a new arrangement of the strips.

        Numbering starts again, so what was waiting from the last one is dropped
        rather than shown under the new arrangement.

        Only ever forwards. Given the run it is already on — a strip that came
        back, say — or an older one, it changes nothing and says so: starting the
        numbering again there would let a frame this strip has already been shown
        past be offered a second time. Returns whether a new run began.
        """
        generation = int(generation)
        with self._lock:
            if generation <= self._generation:
                return False
            self._generation = generation
            self._pending = None
            self._last_accepted_id = 0
            # What the last arrangement ended on is not what this one shows.
            self._last_taken = None
            return True
