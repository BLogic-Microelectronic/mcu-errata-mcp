"""Does the SDK the user names already apply a workaround? (plan 1.3)

``check_before_coding(..., sdk="esp-idf 5.1.2")`` compares the SDK and its
version with each erratum's ``workaround.handled_by`` entries:

- ``since`` set (the first release that applies it): yes from that release on,
  no before it;
- no ``since`` but a ``source_url`` at a release tag (P26): yes from that
  release on, since the code was read there; unknown before it;
- otherwise unknown.

nrfx also covers the ``nrf-mdk`` entries, because the MDK start-up code ships
in the nrfx release.
"""

from __future__ import annotations

import re

from mcu_errata_mcp.core import ErrataRecord, HandledBy

# Names a user may give, mapped to the component names the data uses.
ALIASES = {
    "esp-idf": ("esp-idf",),
    "espidf": ("esp-idf",),
    "idf": ("esp-idf",),
    "nrfx": ("nrfx", "nrf-mdk"),
    "nrf-mdk": ("nrf-mdk",),
}

_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)")


class SdkVersionError(ValueError):
    """The sdk argument is not '<name> <version>'."""


def parse(text: str) -> tuple[tuple[str, ...], tuple[int, ...], str]:
    """(component names, version, the name as given) from e.g. 'ESP-IDF v5.1.2'."""
    m = re.fullmatch(r"\s*([A-Za-z][\w.-]*?)[\s@/]+v?(\d+(?:\.\d+)*)\s*", text or "")
    if not m:
        raise SdkVersionError(
            f"sdk {text!r}: give the SDK and its version, e.g. 'esp-idf 5.1.2' or 'nrfx 3.4.0'"
        )
    name = m.group(1).lower()
    return ALIASES.get(name, (name,)), _numbers(m.group(2)), name


def _numbers(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in text.split("."))


def _at_least(have: tuple[int, ...], need: tuple[int, ...]) -> bool:
    n = max(len(have), len(need))
    return have + (0,) * (n - len(have)) >= need + (0,) * (n - len(need))


def _tag_version(h: HandledBy) -> tuple[int, ...] | None:
    if not h.source_url:
        return None
    ref = h.source_url.split("/blob/", 1)[1].split("/", 1)[0]
    m = re.fullmatch(r"v?(\d+(?:\.\d+)+)", ref)
    return _numbers(m.group(1)) if m else None


def verdict(record: ErrataRecord, components: tuple[str, ...], version: tuple[int, ...]) -> str | None:
    """'yes', 'no' or 'unknown' for the user's SDK, or None when no entry names that SDK."""
    found = None
    for h in record.workaround.handled_by:
        if h.component.lower() not in components:
            continue
        if h.since and _VERSION.fullmatch(h.since.strip()):
            return "yes" if _at_least(version, _numbers(_VERSION.fullmatch(h.since.strip()).group(1))) else "no"
        tag = _tag_version(h)
        if tag is not None and _at_least(version, tag):
            return "yes"
        found = "unknown"
    return found
