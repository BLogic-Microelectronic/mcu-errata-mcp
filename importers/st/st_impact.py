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
# A chapter heading has one number ("3        Revision history"). It ends the
# section before it: without it, a sheet's last erratum ran on into the
# revision history, whose text ("corrupted ... fixed") is not that erratum's.
# A table-of-contents line ends in dot leaders, packed or spaced, and a page number.
TOC = re.compile(r"(?:\.\s?){5,}\s*\d+\s*$")
CHAPTER = re.compile(r"^\s{0,6}(\d{1,2})\s{2,}([A-Z]\S.*?)\s*$")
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


# Set by reading each description (2026-12-28 review of the 724 records this
# script first set): where the words above appear but are not the erratum's
# own effect, or where the description states another effect. None keeps the
# record without impact; the script never sets these from the word rule again.
REVIEWED: dict[str, str | None] = {
    # The "corrupted" start bit comes from another device on the bus; the
    # erratum is that transmission then blocks without a flag.
    **{f"st-stm32f0-{p}-cec-tx-blocked-corrupted-start-bit": None
       for p in ("042", "048", "051", "058", "071", "072", "078", "091", "098")},
    # A corrupted SOF PID from the device is the trigger; the effect is a spurious interrupt.
    **{f"st-stm32g0-{p}-usb-host-wrong-sof-pid-irq": None for p in ("0b0", "0b1", "0c1")},
    # The packets are corrupted already; the erratum is a wrong filter result.
    "st-stm32h5-563-eth-l4-inverse-filter-corrupt": None,
    "st-stm32h7-723-l4-inverse-filter-short-packets": None,
    "st-stm32h7-7r3-l4-inverse-filter-short-packets": None,
    # The ECC flag names the wrong area; no data is corrupted.
    "st-stm32c5-551-562-edata-ecc-flag-wrong-after-prefetch": None,
    # The HardFault is the expected answer to the burst; the erratum is TCF set twice.
    "st-stm32h5-523-octospi-tcf-twice-on-abort": None,
    "st-stm32h5-563-octospi-tcf-twice-on-abort": None,
    # The word matched in the next section before the chapter fix (see CHAPTER).
    "st-stm32f3-334-hrtim-no-open-drain": None,
    "st-stm32f3-373-imprecise-vrefint-calibration": None,
    "st-stm32f7-74x-successive-register-writes-lost": None,
    # A corrupted packet over the air is the trigger; the radio then stays stuck in RX.
    **{f"st-stm32wb0-{p}-radio-rx-lock-aoa-aod-cte": "hang_or_reset" for p in ("05", "05z", "09")},
    # The reference is what is corrupted; the sheet's stated effects include a
    # spurious brown-out reset, not corrupted data.
    **{i: "hang_or_reset" for i in (
        "st-stm32l4-412-vrefint-corrupted-stop-temp-sensor",
        "st-stm32l4-431-vrefint-corrupted-stop-temp-sensor",
        "st-stm32l4-451-vrefint-corrupted-stop-temp-sensor",
        "st-stm32l4-496-vrefint-corrupted-stop-temp-sensor",
        "st-stm32wb-10-vref-corrupted-stop-temp-sensor",
        "st-stm32wb-15-vref-corrupted-stop-temp-sensor",
        "st-stm32wb-55-vref-corrupted-stop-temp-sensor",
    )},
}


def sections(text: str) -> dict[str, str]:
    """Section number -> its heading and body; table-of-contents lines are skipped."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        if TOC.search(line):
            continue
        m = HEAD.match(line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, []).append(m.group(2))
            continue
        c = CHAPTER.match(line)
        if c:
            cur = c.group(1)
            out.setdefault(cur, []).append(c.group(2))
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
        if r.id in REVIEWED:
            if REVIEWED[r.id] is not None:
                found.append((r, REVIEWED[r.id], "set by review"))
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
