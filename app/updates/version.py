from __future__ import annotations

import re
from dataclasses import dataclass

# Prerelease stages in ascending precedence. Anything unrecognised sorts below
# the known stages (rank -1) but — because ``stable`` is compared first — never
# above a final release of the same core version.
_PRE_STAGE_RANK = {"alpha": 0, "beta": 1, "rc": 2}


@dataclass(frozen=True, order=True)
class VersionKey:
    """A comparable version identity. Field order IS the precedence order:
    numeric core first, then final-over-prerelease, then prerelease stage, then
    the trailing prerelease number. ``0.3.5`` beats ``0.3.5-beta2`` because
    ``stable`` (1 vs 0) is weighed before the prerelease fields."""

    release: tuple[int, ...]
    stable: int
    pre_stage: int
    pre_num: int


def _parse_parts(tag: str) -> tuple[tuple[int, ...], bool, str, int]:
    """Split a tag into (release, is_prerelease, prerelease_label, number).
    The label is kept verbatim so callers that need identity (not just ordering)
    can tell ``preview1`` from ``nightly1``."""
    text = str(tag).strip().lower()
    if text.startswith("v"):
        text = text[1:]
    # Build metadata (+build) never participates in precedence or identity, so
    # drop it before anything else — otherwise its digits would leak into core.
    text, _, _build = text.partition("+")
    core, _, pre = text.partition("-")
    nums = [int(part) for part in re.findall(r"\d+", core)] or [0]
    # Canonicalise so 1.0.0 == 1.0 == 1: drop insignificant trailing zeros,
    # keeping at least one component. Comparison no longer depends on how many
    # segments the *other* version happens to have.
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    release = tuple(nums)
    if not pre:
        return release, False, "", 0
    match = re.match(r"([a-z]+)?\.?(\d+)?", pre)
    label = (match.group(1) or "") if match else ""
    number = int(match.group(2)) if (match and match.group(2)) else 0
    return release, True, label, number


def parse_version(tag: str) -> VersionKey:
    release, is_pre, label, number = _parse_parts(tag)
    if not is_pre:
        return VersionKey(release, 1, 0, 0)
    return VersionKey(release, 0, _PRE_STAGE_RANK.get(label, -1), number)


def is_newer_version(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def canonical_version(tag: str) -> str:
    """A stable identity string for a version, used to remember a skipped
    release. Build metadata is dropped and trailing zeros normalised, while the
    prerelease label and number are kept verbatim — so ``beta``, ``beta2``,
    ``rc1``, ``preview1``, ``nightly1`` and the final release never collapse
    into the same skip id."""
    release, is_pre, label, number = _parse_parts(tag)
    core = ".".join(str(part) for part in release)
    if not is_pre:
        return core
    return f"{core}-{label or 'pre'}{number}"


# A supported version tag: optional leading "v", dotted numbers, an optional
# -prerelease and an optional +build suffix (both may appear together). It must
# match in full — "banana" has no numeric core and is not a version.
#
# The prerelease grammar is deliberately limited to what ``_parse_parts`` can
# actually distinguish: a label optionally followed by a number (``beta``,
# ``beta2``, ``beta.2``). A dotted alphabetic tail like ``preview.one`` is
# rejected here rather than silently collapsing to the same canonical id later.
_MAX_TAG_LENGTH = 64
_VERSION_RE = re.compile(r"v?\d+(?:\.\d+)*(?:-[a-z]+(?:\.?\d+)?)?(?:\+[0-9a-z.]+)?", re.IGNORECASE)


def is_valid_version(tag: str) -> bool:
    text = str(tag).strip()
    # Bound the length before any parsing so an absurd numeric tag can never
    # reach int() on a huge string.
    if not text or len(text) > _MAX_TAG_LENGTH:
        return False
    return bool(_VERSION_RE.fullmatch(text))
