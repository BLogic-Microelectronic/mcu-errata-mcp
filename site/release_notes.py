#!/usr/bin/env python3
"""The "Errata changed in this release" section of a release's notes.

    python site/release_notes.py --since v1.0.0 [--until v1.1.0]

Reads the data changes between two git refs from the first-parent history
(``changes.py``) and prints a markdown section: per manufacturer and family,
the errata added, changed and removed, and the pull requests that did it.
Without ``--since`` it covers the whole history up to ``--until``. The
release workflow (``.github/workflows/release-notes.yml``) appends it to the
notes of each published release.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build_site import VENDOR_NAMES  # noqa: E402
from changes import changes  # noqa: E402

MARKER = "<!-- mcu-errata-mcp errata changes -->"
IDS_SHOWN = 10


def section(repo: Path, since: str | None, until: str = "HEAD") -> str:
    spec = f"{since}..{until}" if since else until
    families: dict[tuple[str, str], dict[str, set[str]]] = {}
    prs: dict[tuple[str, str], set[int]] = {}
    for c in changes(repo, spec):
        for f in c.families:
            key = (f.vendor, f.family)
            slot = families.setdefault(key, {"added": set(), "changed": set(), "removed": set()})
            slot["added"] |= set(f.added)
            slot["changed"] |= set(f.changed)
            slot["removed"] |= set(f.removed)
            if c.pr:
                prs.setdefault(key, set()).add(c.pr)
    lines = [MARKER, "## Errata changed in this release", ""]
    if not families:
        return "\n".join(lines + ["No errata record changed.", ""])
    for key in sorted(families):
        slot = families[key]
        # An id added and later changed in the same release counts as added.
        slot["changed"] -= slot["added"] | slot["removed"]
        counts = ", ".join(f"{len(ids)} {word}" for word, ids in slot.items() if ids)
        if not counts:
            continue
        pr = ", ".join(f"#{n}" for n in sorted(prs.get(key, ())))
        name = f"{VENDOR_NAMES.get(key[0], key[0])} {key[1]}"
        lines.append(f"- **{name}**: {counts}" + (f" ({pr})" if pr else ""))
        for word, ids in slot.items():
            if ids and len(ids) <= IDS_SHOWN:
                lines.append(f"  - {word.capitalize()}: " + ", ".join(f"`{i}`" for i in sorted(ids)))
    return "\n".join(lines + [""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--since", help="the previous release tag (default: the whole history)")
    ap.add_argument("--until", default="HEAD")
    ap.add_argument("--repo", type=Path, default=HERE.parent)
    args = ap.parse_args(argv)
    print(section(args.repo, args.since, args.until), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
