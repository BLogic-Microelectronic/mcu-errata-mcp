"""importers/st/st_impact.py: sections, the word rule and the reviewed records.

The maintainer's review of b57fae2c found impacts that the sheet's words did
not support: a last section that ran on into the revision history, and
"corrupt" used for a trigger rather than the erratum's effect.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("st_impact", ROOT / "importers" / "st" / "st_impact.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["st_impact"] = mod
    spec.loader.exec_module(mod)
    return mod


SHEET = """\
2.2.8     Imprecise VREFINT calibration values
          Description: some devices may have imprecise VREFINT calibration values.
          Work-around: None.
DocID022714 Rev 6                       23/26
3         Revision history
          Table 4. Document revision history
          03-Oct-2013  2   Section 2.4.2: SPI CRC may be corrupted when a peripheral ...
"""


def test_a_chapter_heading_ends_the_last_section():
    m = _module()
    secs = m.sections(SHEET)
    assert "corrupted" not in secs["2.2.8"]
    assert m.stated_impact(secs["2.2.8"]) is None
    assert "Revision history" in secs["3"]


def test_table_of_contents_lines_are_not_sections():
    m = _module()
    secs = m.sections("3         Revision history . . . . . . . . . . . . 20\n")
    assert secs == {}


@pytest.mark.parametrize(
    "text,impact",
    [
        ("Description\nReceived data may be corrupted upon clearing ABREN.", "data_corruption"),
        ("Description\nThe erased memory is not corrupted and PGAERR is set.", None),
        ("Description\nThe device may hang up when entering Stop.", "hang_or_reset"),
        ("Description\nNothing is said.\nWorkaround\nOtherwise data is corrupted.", None),
    ],
)
def test_the_word_rule(text, impact):
    hit = _module().stated_impact(text)
    assert (hit[0] if hit else None) == impact


def test_reviewed_records_carry_the_reviewed_impact():
    reviewed = _module().REVIEWED
    records = {r.id: r for r in load_dataset().records}
    for rid, impact in reviewed.items():
        assert rid in records, rid
        got = records[rid].impact.value if records[rid].impact else None
        assert got == impact, rid
