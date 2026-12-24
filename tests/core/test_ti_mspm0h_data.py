"""Checks on the MSPM0H3215/MSPM0H3216 data from TI SLAZ763 (data/ti/mspm0h)."""

from __future__ import annotations

from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset, resolve_revision
from mcu_errata_mcp.query import make_query_tools

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
SLAZ763_FILE = DATA_DIR / "ti" / "mspm0h" / "errata-slaz763.yaml"

pytestmark = pytest.mark.skipif(
    not SLAZ763_FILE.is_file(), reason="SLAZ763 data absent"
)


@pytest.fixture(scope="module")
def real():
    return load_dataset(DATA_DIR)


def test_slaz763_is_complete(real):
    recs = [r for r in real.records if r.source.document_id == "SLAZ763"]
    assert len(recs) == 57  # functional advisory table of SLAZ763C
    refs = {r.vendor_ref: r for r in recs}
    assert len(refs) == 57
    assert {(r.source.document_revision, str(r.source.date)) for r in recs} == {
        ("C", "2026-12-30")
    }
    # Listed without a mark; the errata notes say it does not affect this device.
    assert "FLASH_ERR_04" not in refs
    # Added in revision C; I2C_ERR_14 has no record on another MSPM0 sheet.
    assert {"I2C_ERR_14", "RST_ERR_02", "UART_ERR_14"} <= set(refs)
    # SLAZ763C names 4.7 kOhm with 10 nF, not SLAZ761's 1 kOhm.
    assert "4.7 kOhm" in refs["RST_ERR_02"].workaround.summary
    assert all(list(r.affected_silicon_revisions) == ["A"] for r in recs)
    assert {"LFXT_ERR_03", "LFXT_ERR_04", "PMCU_ERR_13", "SWD_ERR_01"} <= set(refs)
    # Same number, different issue from SLAZ742's RST_ERR_01.
    assert "608 us" in refs["RST_ERR_01"].description_summary


def test_mspm0h_chip_and_revisions(real):
    chip = real.find_chip("MSPM0H3216")
    assert list(chip.part_numbers) == ["MSPM0H3215", "MSPM0H3216"]
    assert real.find_chip("MSPM0H3215").key == chip.key
    # SLAZ763C covers the -Q1 parts; they match by prefix.
    assert real.find_chip("MSPM0H3216-Q1").key == chip.key
    assert resolve_revision(real, chip, "1").name == "A"


def test_mspm0h_queries(real):
    tools = make_query_tools(real)
    dbg = tools["check_before_coding"](chip="MSPM0H3216", peripheral="swd")
    assert "ti-mspm0h-debug-swd-err-01" in {e["id"] for e in dbg["errata"]}
