"""STM32 REV_ID is a 16-bit field; the errata sheets' REV_ID[15:0] is its width.

The sheets write the field as REV_ID[15:0]. Read as a position, that points at
bits 15:0 of DBGMCU_IDCODE, where the reference manuals put DEV_ID (bits 11:0);
REV_ID sits in bits 31:16. A revision map may state the position only through
id_source.read, taken from the reference manual with its section (P25).
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.query.revision_check import revision_check

DATA = Path(__file__).resolve().parents[2] / "data"
# "REV_ID is bits 15:0 of ...", "gives REV_ID as bits 15:0", "bit 15:0 of DBGMCU".
POSITION_15_0 = re.compile(r"\bbits? 15:0\b|\b15:0 of DBG", re.IGNORECASE)


def _maps():
    for path in sorted(DATA.glob("*/*/revisions-*.yaml")):
        yield path, path.read_text(encoding="utf-8")


def test_no_revision_map_places_rev_id_in_bits_15_0():
    bad = [p.relative_to(DATA).as_posix() for p, text in _maps() if POSITION_15_0.search(text)]
    assert bad == [], f"REV_ID placed in bits 15:0 (that is DEV_ID): {bad}"


def test_st_rev_id_reads_take_bits_31_16():
    reads = 0
    for path, text in _maps():
        doc = yaml.safe_load(text)
        ids = doc.get("id_source") or {}
        if doc.get("vendor") != "st" or not ids.get("read") or ids.get("field") != "REV_ID":
            continue
        read = ids["read"]
        assert (read["lsb"], read["bits"]) == (16, 16), path.name
        assert read.get("document_id", "").startswith("RM"), path.name
        reads += 1
    assert reads >= 49


def test_get_revision_check_does_not_place_rev_id_in_bits_15_0():
    ds = load_dataset()
    out = revision_check(ds, "STM32C011F6")
    assert out["status"] == "no_verified_register"
    assert not any(POSITION_15_0.search(n) for n in out["notes"])
    assert any("bit position, which is not given" in n for n in out["notes"])
