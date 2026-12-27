"""Propose `impact` for ST records from the description in their own errata sheet.

    python3 -I importers/st/st_impact.py --text DIR [--write]

DIR holds `pdftotext -layout` output of the ST errata sheets the records cite,
one ``<pdf name>.txt`` per sheet (the pdf name is the last part of the
record's source.url). For each ST record with no impact, the script finds the
record's section (source.section) in its sheet, takes the description (the
text before "Workaround"), and sets impact only when that description says
the effect in so many words:

- hardware_damage: "permanent damage", "damage to the device/pin";
- data_corruption: "corrupt", "corrupted", "corruption", "data ... lost",
  "data loss", "loss of data";
- hang_or_reset: "deadlock", "hang", "hung", "hard fault", "lock up", "lockup".

A match right after "not", "no", "never" or "without" ("is not corrupted")
does not count. Everything else stays without impact: the sheets rarely say
that an erratum is only functional, and this script never guesses it. The
sheet must be the revision the record cites; a record whose sheet or section
is not found is left as it is. Prints what it would change; --write edits the
YAML files (one ``impact:`` line before ``workaround:``).
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

from mcu_errata_mcp.core import load_dataset

HEAD = re.compile(r"^\s{0,6}(\d+(?:\.\d+)+)\s+(\S.*?)\s*$")
RULES = [
    (
        "hardware_damage",
        r"\b(?:permanent(?:ly)?\s+damage[ds]?|damage[ds]?\s+(?:to\s+)?the\s+(?:device|chip|i/?o|pin))",
    ),
    (
        "data_corruption",
        r"\bcorrupt(?:s|ed|ion|ing)?\b|\bdata\s+(?:is|are|can\s+be|may\s+be|might\s+be|gets?)\s+lost\b"
        r"|\b(?:loss|lost)\s+of\s+data\b|\bdata\s+loss\b",
    ),
    (
        "hang_or_reset",
        r"\bdead[\s-]?lock(?:s|ed)?\b|\bhangs?\b|\bhung\b|\bhanging\b|\bhard\s?fault\b"
        r"|\block(?:s|ed)?[\s-]?up\b|\blockup\b",
    ),
]
NEGATED = re.compile(r"\b(?:not|no|never|without)\W+(?:\w+\W+)?(?:be\W+)?$", re.I)


def sections(text: str) -> dict[str, str]:
    """Section number -> its heading and body; table-of-contents lines are skipped."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        m = HEAD.match(line)
        if m and "....." not in line:
            cur = m.group(1)
            out.setdefault(cur, []).append(m.group(2))
            continue
        if cur:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def stated_impact(section: str) -> tuple[str, str] | None:
    """(impact, the words that state it) from a section's description, or None."""
    desc = re.split(r"\n\s*Workaround\b", section, maxsplit=1)[0]
    flat = re.sub(r"\s+", " ", desc)
    for impact, pattern in RULES:
        for m in re.finditer(pattern, flat, re.I):
            if NEGATED.search(flat[max(0, m.start() - 40) : m.start()]):
                continue
            return impact, flat[max(0, m.start() - 80) : m.end() + 40]
    return None


def revision_of(text: str) -> str | None:
    m = re.search(r"Rev\s+(\d+)", text)
    return m.group(1) if m else None


def proposals(text_dir: Path) -> list[tuple[object, str, str]]:
    ds = load_dataset(ROOT / "data")
    cache: dict[Path, tuple[str | None, dict[str, str]]] = {}
    found = []
    for r in ds.records:
        if r.vendor != "st" or r.impact is not None or r.reference_only:
            continue
        f = text_dir / (r.source.url.rsplit("/", 1)[1].removesuffix(".pdf") + ".txt")
        if not f.exists():
            continue
        if f not in cache:
            text = f.read_text(errors="replace")
            cache[f] = (revision_of(text), sections(text))
        rev, secs = cache[f]
        if rev != str(r.source.document_revision) or r.source.section not in secs:
            continue
        hit = stated_impact(secs[r.source.section])
        if hit:
            found.append((r, *hit))
    return found


def write(found: list[tuple[object, str, str]]) -> int:
    want = {r.id: impact for r, impact, _ in found}
    done = 0
    for f in sorted((ROOT / "data" / "st").rglob("*.yaml")):
        lines = f.read_text().splitlines(keepends=True)
        out, cur, changed = [], None, False
        for line in lines:
            m = re.match(r"^- id: (\S+)", line)
            if m:
                cur = m.group(1)
            if cur in want and line.startswith("  workaround:"):
                out.append(f"  impact: {want.pop(cur)}\n")
                changed, done = True, done + 1
            out.append(line)
        if changed:
            f.write_text("".join(out))
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--text", type=Path, required=True)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    found = proposals(args.text)
    for r, impact, words in found:
        print(f"{r.id}\t{impact}\t{words}")
    print(Counter(i for _, i, _ in found), file=sys.stderr)
    if args.write:
        print(f"wrote {write(found)} records", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
