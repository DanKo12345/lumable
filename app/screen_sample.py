"""Spatial analysis of one captured screen frame → one representative colour.

Qt-free and **stateless**: given a BGRA frame (as ``mss`` produces) plus its
dimensions and a :class:`SampleConfig`, it returns a single RGB. It never looks
at previous frames — the temporal side (smoothing, flash limiting) lives in
:mod:`app.screen_temporal`, so "what colour is in *this* frame" can be tested on
its own, and a jittery result can be diagnosed without replaying a stream.

Frame format (the contract the whole module is built on): ``mss`` buffers are
**BGRA, row-major, tightly packed**. The byte offset of pixel ``(x, y)`` is
``(y * width + x) * channels`` and the channels are ``B, G, R, A``.

The two ideas that make this look better than a whole-screen average:

- **Edge-weighted sampling.** A bias light usually sits behind the monitor, so
  the colours near the screen's border set the mood more than the middle does.
- **Black-bar rejection.** Letterboxed video (or pillarboxed 4:3) must not
  average its black bars into the result, which would drag everything to grey.

Optionally the colour is the **dominant** hue cluster rather than a blend, so a
mostly-grey screen with one strong colour reflects that colour instead of a
muddy mean.
"""

from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]
PixelBuffer = bytes | bytearray

# A row/column counts as part of a black bar only if it is this dark; and we
# never trim more than this fraction from a side, so a genuinely dark scene is
# not mistaken for one giant letterbox.
_BAR_LUMA_MAX = 22
_BAR_MAX_FRACTION = 0.45
# Hue buckets for dominant-colour extraction, plus one bin for near-grey pixels.
_HUE_BINS = 12


@dataclass(frozen=True)
class SampleConfig:
    """How a frame is reduced to one colour. All spatial, no history."""

    edge_weight: float = 1.6      # 0 = uniform; higher favours the border
    dominant: bool = True          # pick the strongest hue cluster vs blend all
    reject_black_bars: bool = True
    sample_step: int = 1           # sample every Nth pixel (caller sizes for speed)
    chroma_floor: int = 6          # keep near-grey frames from weighting to nothing


@dataclass(frozen=True)
class ActiveRect:
    left: int
    top: int
    right: int   # exclusive
    bottom: int  # exclusive

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


def sample_step_for(width: int, height: int, target_samples: int = 2500) -> int:
    """A 2-D grid step that yields roughly ``target_samples`` samples.

    Both x and y advance by the step here, so the sample count falls as the
    step *squared* — the old linear ``pixels // target`` (meant for a flat pass)
    would take a step of ~830 on Full HD and sample about six pixels. The square
    root keeps the grid near the target at any resolution.
    """
    pixels = max(1, int(width) * int(height))
    return max(1, round((pixels / max(1, target_samples)) ** 0.5))


def _first_bright(lines) -> int:
    import numpy as np

    # Equivalent to integer mean <= _BAR_LUMA_MAX for a dark line.
    b, g, r = np.moveaxis(lines, -1, 0)
    totals = np.maximum(np.maximum(b, g), r).sum(axis=1)
    bright = totals >= (_BAR_LUMA_MAX + 1) * lines.shape[1]
    return int(bright.argmax()) if bright.any() else len(lines)


def _scan_bar(lines, limit: int) -> int:
    """Probe a sparse grid, then refine only the last dark interval."""
    if limit <= 0 or _first_bright(lines[:1]) == 0:
        return 0
    stride = max(1, limit // 24)
    coarse = lines[:limit:stride]
    index = _first_bright(coarse)
    if stride == 1:
        return index
    start = (index - 1) * stride + 1
    return start + _first_bright(lines[start:min(index * stride, limit)])


def detect_active_rect(buffer: PixelBuffer, width: int, height: int, *, channels: int = 4) -> ActiveRect:
    """The rectangle left once near-black letterbox/pillarbox bars are trimmed.

    Trims from each side only while whole rows/columns are dark, capped so a dark
    scene never collapses to nothing. Returns the full frame when nothing is
    trimmed (the common case).
    """
    if width <= 0 or height <= 0 or len(buffer) < width * height * channels:
        return ActiveRect(0, 0, max(0, width), max(0, height))

    col_step = max(1, width // 64)
    row_step = max(1, height // 64)
    max_v = int(height * _BAR_MAX_FRACTION)
    max_h = int(width * _BAR_MAX_FRACTION)

    import numpy as np

    pixels = np.frombuffer(buffer, dtype=np.uint8, count=width * height * channels).reshape(height, width, channels)
    rows = pixels[:, ::col_step, :3]
    cols = pixels[::row_step, :, :3].swapaxes(0, 1)
    top = _scan_bar(rows, max_v)
    bottom = height - _scan_bar(rows[::-1], max_v)
    left = _scan_bar(cols, max_h)
    right = width - _scan_bar(cols[::-1], max_h)

    if right - left < width // 8 or bottom - top < height // 8:
        return ActiveRect(0, 0, width, height)  # trimmed too aggressively — trust nothing
    return ActiveRect(left, top, right, bottom)


def _edge_proximity(positions, start: int, end: int):
    import numpy as np

    distance = np.minimum(positions - start, end - 1 - positions)
    return 1.0 - np.maximum(0, distance) / max(1.0, (end - start) / 2.0)


def _hue_bins(r, g, b, grey):
    """Match colorsys.rgb_to_hsv, including rounding at hue boundaries."""
    import numpy as np

    r, g, b = r / 255.0, g / 255.0, b / 255.0
    high = np.maximum(np.maximum(r, g), b)
    low = np.minimum(np.minimum(r, g), b)
    spread = np.where(high == low, 1.0, high - low)
    rc, gc, bc = (high - r) / spread, (high - g) / spread, (high - b) / spread
    hue = np.where(r == high, bc - gc, np.where(g == high, 2.0 + rc - bc, 4.0 + gc - rc))
    buckets = ((hue / 6.0 % 1.0) * _HUE_BINS).astype(np.intp)
    np.minimum(buckets, _HUE_BINS - 1, out=buckets)
    buckets[grey] = _HUE_BINS
    return buckets.ravel()


def extract_color(
    buffer: PixelBuffer,
    width: int,
    height: int,
    config: SampleConfig | None = None,
    *,
    rect: ActiveRect | None = None,
    edge_rect: ActiveRect | None = None,
) -> RGB:
    """Reduce a BGRA frame to one representative RGB (see the module docstring).

    ``rect`` is the part of the frame that is sampled; ``edge_rect`` is the one
    whose border the edge weighting favours, by default the same. They differ
    for a zone: half a screen is sampled, but its inner side is the middle of
    the picture, not a border.
    """
    config = config or SampleConfig()
    channels = 4
    if width <= 0 or height <= 0 or len(buffer) < width * height * channels:
        return (0, 0, 0)

    rect = rect or (
        detect_active_rect(buffer, width, height, channels=channels)
        if config.reject_black_bars
        else ActiveRect(0, 0, width, height)
    )
    edge_rect = edge_rect or rect
    step = max(1, config.sample_step)

    if not rect.width or not rect.height:
        return (0, 0, 0)

    import numpy as np

    # Slice the capture buffer before doing any arithmetic. Even on a 4K
    # monitor, the live path processes only the requested grid of samples.
    pixels = np.frombuffer(buffer, dtype=np.uint8, count=width * height * channels).reshape(height, width, channels)
    grid = pixels[rect.top:rect.bottom:step, rect.left:rect.right:step, :3]
    horizontal = _edge_proximity(np.arange(rect.left, rect.right, step), edge_rect.left, edge_rect.right)
    vertical = _edge_proximity(np.arange(rect.top, rect.bottom, step), edge_rect.top, edge_rect.bottom)

    # Bound temporary storage even for callers requesting every pixel.
    batch_rows = max(1, 16384 // grid.shape[1])
    totals = np.zeros((4, _HUE_BINS + 1))
    for start in range(0, len(grid), batch_rows):
        batch = slice(start, start + batch_rows)
        b, g, r = np.moveaxis(grid[batch], -1, 0)
        chroma = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
        edge = 1.0 + config.edge_weight * np.maximum(horizontal, vertical[batch, None])
        weights = (chroma.astype(np.float64) + config.chroma_floor) * edge
        bins = _hue_bins(r, g, b, chroma <= config.chroma_floor)
        for total, values in zip(totals, (weights, r * weights, g * weights, b * weights), strict=True):
            total += np.bincount(bins, weights=values.ravel(), minlength=_HUE_BINS + 1)

    bins_w, bins_r, bins_g, bins_b = totals.tolist()
    if config.dominant:
        best = max(range(_HUE_BINS), key=bins_w.__getitem__)
        w = bins_w[best]
        if w > 0 and w >= bins_w[_HUE_BINS] * 0.5:
            return (round(bins_r[best] / w), round(bins_g[best] / w), round(bins_b[best] / w))

    total_w = sum(bins_w)
    if total_w > 0:
        return (round(sum(bins_r) / total_w), round(sum(bins_g) / total_w), round(sum(bins_b) / total_w))
    b, g, r = grid.mean(axis=(0, 1))
    return (int(r), int(g), int(b))


def extract_zones(buffer: PixelBuffer, width: int, height: int, config: SampleConfig) -> tuple[RGB, RGB]:
    """Sample both halves from the same grab and exclude black bars only once."""
    if width <= 0 or height <= 0 or len(buffer) < width * height * 4:
        return (0, 0, 0), (0, 0, 0)
    rect = detect_active_rect(buffer, width, height) if config.reject_black_bars else ActiveRect(0, 0, width, height)
    middle = width // 2
    if not rect.left < middle < rect.right:
        color = extract_color(buffer, width, height, config, rect=rect)
        return color, color
    # Each half is weighted toward the picture's own border: the seam between
    # them is the middle of the screen and must not count as an edge.
    return (
        extract_color(
            buffer, width, height, config, rect=ActiveRect(rect.left, rect.top, middle, rect.bottom), edge_rect=rect
        ),
        extract_color(
            buffer, width, height, config, rect=ActiveRect(middle, rect.top, rect.right, rect.bottom), edge_rect=rect
        ),
    )
