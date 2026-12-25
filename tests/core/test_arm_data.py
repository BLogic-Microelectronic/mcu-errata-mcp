"""Arm Cortex-M core errata (reference-only, from Arm's errata notices)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.core.resolve import ChipNotCoveredError, resolve_chip

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(not (ROOT / "data" / "arm").is_dir(), reason="shipped data not present")


@pytest.fixture(scope="module")
def dataset():
    return load_dataset()


@pytest.mark.parametrize(
    ("query", "family", "count"),
    [("Cortex-M0+", "cortexm0plus", 2), ("Cortex-M4", "cortexm4", 6), ("cortex-m7", "cortexm7", 26), ("Cortex-M33", "cortexm33", 34)],
)
def test_cores_resolve(dataset, query, family, count):
    info = resolve_chip(dataset, query)
    assert (info.vendor, info.family, info.errata_count) == ("arm", family, count)


def test_cortex_m3_is_not_the_m33(dataset):
    with pytest.raises(ChipNotCoveredError):
        resolve_chip(dataset, "Cortex-M3")


def test_records_hold_facts_only(dataset):
    arm = [r for r in dataset.records if r.vendor == "arm"]
    assert len(arm) == 68
    for r in arm:
        assert r.reference_only and r.vendor_ref and r.id.endswith(r.vendor_ref)
        assert r.source.section == r.vendor_ref and r.source.page
        assert r.source.url.startswith("https://documentation-service.arm.com/static/")
        assert [t for t in r.tags if t.startswith("category_")]
        if r.fixed_in_revision:
            assert r.fixed_in_revision not in r.affected_silicon_revisions


def _sden():
    spec = importlib.util.spec_from_file_location("sden", ROOT / "importers" / "arm" / "sden.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sden"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_importer_reads_both_notice_layouts():
    text = (
        "Contents\f"
        "2.5. Category B\n752770: Some invented title\n   Category B\n   Present in: r0p0, r0p1\n\f"
        "Category C\n1080541\nAnother invented title\nStatus\nAffects: Cortex-M33\n"
        "Fault Type: Programmer Category C\nFault Status: Present in r0p0, r0p1 and r0p2. Fixed in r0p3.\n"
    )
    a, b = _sden().parse(text)
    assert (a.number, a.category, a.affected, a.fixed_in, a.page) == ("752770", "b", ["r0p0", "r0p1"], None, 2)
    assert (b.number, b.category, b.affected, b.fixed_in, b.page) == ("1080541", "c", ["r0p0", "r0p1", "r0p2"], "r0p3", 3)
