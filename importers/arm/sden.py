"""Write reference-only records from Arm Software Developer Errata Notices.

    python importers/arm/sden.py CORE TEXT_FILE > data/arm/<family>/errata-<doc>.yaml

TEXT_FILE is ``pdftotext -layout`` output of the notice (pages split by form
feeds). For each erratum the script reads only facts: its number, its
category, the revisions its status line names and the one it is fixed in,
and the page it starts on. Arm's notices may not be reproduced without Arm's
written permission (their proprietary notice), so nothing else is kept: no
title, description or workaround. The peripheral class of each erratum is
ours, from ``CLASSES`` below.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass

# Our own peripheral class for each erratum number, from the part of the core
# its entry is about (debug and trace, interrupts and faults, caches, the
# power controller, or the core itself). Not copied from the notice.
CLASSES: dict[str, dict[str, str]] = {
    "cortexm0plus": {"777019": "debug", "789069": "debug"},
    "cortexm4": {
        "752770": "core", "776924": "core", "806422": "debug",
        "838869": "interrupt", "839676": "core", "1299509": "debug",
    },
    "cortexm7": {
        "1259864": "cache", "412512": "debug", "426115": "interrupt", "440977": "interrupt",
        "565285": "core", "1013783": "cache", "2328489": "core", "443753": "cache",
        "399743": "core", "408519": "debug", "416915": "interrupt", "421025": "core",
        "422825": "core", "423541": "interrupt", "431216": "interrupt", "449383": "core",
        "486321": "debug", "505438": "debug", "513195": "debug", "636315": "core",
        "702596": "debug", "1267980": "cache", "1313001": "cache", "1315869": "core",
        "1518990": "debug", "3092511": "debug",
    },
    "cortexm33": {
        "764623": "interrupt", "784769": "core", "789130": "core", "839443": "debug",
        "2219175": "core", "770545": "interrupt", "778249": "interrupt", "787405": "core",
        "788875": "debug", "795154": "debug", "796137": "debug", "797273": "debug",
        "801633": "debug", "803047": "interrupt", "811381": "debug", "812148": "debug",
        "832634": "debug", "836306": "debug", "840453": "debug", "849231": "debug",
        "851802": "interrupt", "855792": "debug", "857433": "interrupt", "861432": "debug",
        "875823": "core", "937163": "core", "1015127": "power", "1080541": "core",
        "1113997": "interrupt", "1367266": "debug", "1435973": "interrupt", "1453380": "interrupt",
        "1540599": "interrupt", "2435965": "debug",
    },
}

_REV = re.compile(r"r\d+p\d+")
_ID = re.compile(r"^(\d{6,7})(?::|\s*$)")
_STATUS = re.compile(r"^(?:Fault:?\s*Status:\s*)?Present in:?\s*(.+)$")
_CATEGORY = re.compile(r"\bCat(?:egory)?\s+([ABC])\b(\s*\(?[Rr]are\)?)?")


@dataclass
class Erratum:
    number: str
    category: str  # "a", "a_rare", "b", "b_rare" or "c"
    affected: list[str]
    fixed_in: str | None
    page: int


def parse(text: str) -> list[Erratum]:
    """Every erratum entry of the notice: the lines from its number to its status line."""
    lines: list[str] = []
    pages: list[int] = []
    for n, page in enumerate(text.split("\f"), 1):
        for line in page.splitlines():
            lines.append(line)
            pages.append(n)
    out: list[Erratum] = []
    for i, line in enumerate(lines):
        s = line.strip()
        m = _STATUS.match(s)
        if not m or not (s.startswith("Fault") or s.startswith("Present in")):
            continue
        j = next((k for k in range(i - 1, max(i - 60, -1), -1) if _ID.match(lines[k].strip())), None)
        if j is None:
            raise ValueError(f"no erratum number above line {i}: {s!r}")
        number = _ID.match(lines[j].strip()).group(1)
        category = None
        for k in range(j, i + 1):
            c = _CATEGORY.search(lines[k])
            if c and ("Fault Type" in lines[k] or lines[k].strip().startswith("Cat")):
                category = c.group(1).lower() + ("_rare" if c.group(2) else "")
        if category is None:
            raise ValueError(f"{number}: no category")
        status = m.group(1)
        present, _, fixed = status.partition("Fixed in")
        affected = _REV.findall(present)
        fixed_in = (_REV.findall(fixed) or [None])[0]
        out.append(Erratum(number, category, affected, fixed_in, pages[j]))
    numbers = [e.number for e in out]
    if len(numbers) != len(set(numbers)):
        raise ValueError("an erratum number appears twice")
    return out


def records(core: str, errata: list[Erratum], source: dict, parts: list[str]) -> list[dict]:
    out = []
    for e in sorted(errata, key=lambda e: int(e.number)):
        cls = CLASSES[core][e.number]
        tags = [f"category_{e.category}"]
        out.append(
            {
                "id": f"arm-{core}-{cls}-{e.number}",
                "vendor_ref": e.number,
                "reference_only": True,
                "vendor": "arm",
                "family": core,
                "part_numbers": parts,
                "affected_silicon_revisions": e.affected,
                "fixed_in_revision": e.fixed_in,
                "peripheral": cls,
                "source": {**source, "section": e.number, "page": e.page},
                "tags": tags,
            }
        )
    return out


def to_yaml(header: str, recs: list[dict]) -> str:
    out = [header.rstrip("\n"), "schema_version: '0.4'", "kind: errata", "records:"]
    for r in recs:
        out.append(f"- id: {r['id']}")
        out.append(f"  vendor_ref: '{r['vendor_ref']}'")
        out.append("  reference_only: true")
        out.append(f"  vendor: {r['vendor']}")
        out.append(f"  family: {r['family']}")
        out.append("  part_numbers:")
        out += [f"  - {p}" for p in r["part_numbers"]]
        out.append("  affected_silicon_revisions:")
        out += [f"  - {v}" for v in r["affected_silicon_revisions"]]
        out.append(f"  fixed_in_revision: {r['fixed_in_revision'] or 'null'}")
        out.append(f"  peripheral: {r['peripheral']}")
        out.append("  source:")
        for k in ("document_id", "document_revision", "date", "title", "url", "section", "page"):
            v = r["source"][k]
            out.append(f"    {k}: {v if k == 'page' else json.dumps(str(v))}")
        out.append("  tags:")
        out += [f"  - {t}" for t in r["tags"]]
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    core, text_file, source_json, parts_csv, header_file = argv
    errata = parse(open(text_file, encoding="utf-8").read())
    recs = records(core, errata, json.loads(source_json), parts_csv.split(","))
    sys.stdout.write(to_yaml(open(header_file, encoding="utf-8").read(), recs))
    print(f"{len(recs)} records", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
