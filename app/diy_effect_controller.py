from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer, Signal

from app.color_stream import ColorStreamEngine
from app.diy_effects import DiyEffect, color_at, playback_scale, total_duration_ms

# The raw timeline is folded back by whole loops once it passes this, so the
# float keeps its precision on a strip left running for days.
_RAW_WRAP_MS = 1.0e8


def stream_smoothing(effect: DiyEffect) -> float:
    """How much the stream eases between frames. A cut or a strobe has to land
    at once; easing would smear it over several frames."""
    hard = any(step.transition_ms == 0 or step.motion == "strobe" for step in effect.steps)
    return 1.0 if hard else 0.6


class DiyEffectController(QObject):
    """Streams a user-built ("DIY") colour-stop animation to a sink (BLE write)
    through :class:`ColorStreamEngine`, so it runs on any controller regardless of
    its firmware effects. The pure timeline maths live in app.diy_effects; this is
    just the timer + engine glue (mirrors SoftwareEffectController)."""

    color_changed = Signal(int, int, int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine = ColorStreamEngine(self, send_interval_ms=70)
        self._effect: DiyEffect | None = None
        # Position on the raw timeline. It advances by wall time over the scale
        # in force at each tick, so moving the speed slider changes the pace
        # from here on instead of jumping to another place in the loop.
        self._raw_ms = 0.0
        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(33)  # ~30 fps generation
        self._timer.timeout.connect(self._tick)

    def configure(self, effect: DiyEffect) -> None:
        self._effect = effect
        if self.is_running():
            self._engine.set_smoothing(stream_smoothing(effect))

    def is_running(self) -> bool:
        return self._timer.isActive()

    def start(self, sink: Callable[[int, int, int], None]) -> None:
        if self.is_running() or self._effect is None:
            return
        self._raw_ms = 0.0
        self._engine.set_smoothing(stream_smoothing(self._effect))
        self._engine.start(sink, initial=(0, 0, 0))
        self._elapsed.restart()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._engine.stop()

    def stream_error_count(self) -> int:
        return self._engine.error_count()

    def last_stream_error(self) -> str:
        return self._engine.last_error()

    def _tick(self) -> None:
        effect = self._effect
        if effect is None or not effect.steps:
            return
        self._advance(effect, self._elapsed.restart())
        red, green, blue = color_at(effect, self._raw_ms)
        self._engine.set_target(red, green, blue)
        self.color_changed.emit(red, green, blue)

    def _advance(self, effect: DiyEffect, elapsed_ms: float) -> None:
        self._raw_ms += elapsed_ms / playback_scale(effect)
        total = total_duration_ms(effect)
        if total > 0 and self._raw_ms > _RAW_WRAP_MS:
            self._raw_ms %= total
