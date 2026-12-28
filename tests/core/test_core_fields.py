"""P28: every revision map names its cores and core revisions, or marks them unverified."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml
from mcu_errata_mcp.core import build_server, load_dataset

DATA = Path(__file__).resolve().parents[2] / "data"
MAPS = sorted(DATA.glob("*/*/revisions-*.yaml"))


@pytest.fixture(scope="module")
def ds():
    return load_dataset()


@pytest.mark.parametrize("path", MAPS, ids=lambda p: p.relative_to(DATA).as_posix())
def test_cores_set_or_unverified(path):
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "cores" in doc, "every revision map says which cores its document names (null if none)"
    unverified = set(doc.get("unverified_fields", ()))
    assert not unverified & {"cores", "core_revisions"}
    revs = [r.get("core_revisions") for r in doc["revisions"]]
    if doc["vendor"] == "arm":
        assert doc["cores"] == doc["part_numbers"]
        return
    if any(revs):
        assert all(revs), "a core revision is given for every silicon revision or for none"
        assert all(set(r) <= set(doc["cores"]) for r in revs)


def test_core_names_are_arm_part_numbers_where_arm_has_data(ds):
    arm = {p for m in ds.revision_maps if m.vendor == "arm" for p in m.part_numbers}
    named = {c for m in ds.revision_maps for c in m.cores}
    assert named and all(c.startswith("CORTEX-M") for c in named)
    assert {"CORTEX-M4", "CORTEX-M7"} <= named & arm


def test_check_before_coding_points_to_the_arm_errata_of_the_core(ds):
    server, _ = build_server(ds)

    def notes(**args):
        r = asyncio.run(server.call_tool("check_before_coding", args))
        d = r[1] if isinstance(r, tuple) else r.structured_content
        return [n for n in d["notes"] if "Arm lists" in n]

    with_rev = notes(chip="STM32F746NG", peripheral="core", silicon_revision="Z")
    assert len(with_rev) == 1 and "CORTEX-M7 r0p1" in with_rev[0] and "silicon_revision='r0p1'" in with_rev[0]
    without = notes(chip="STM32F407VG", peripheral="core")
    assert len(without) == 1 and "read CPUID" in without[0]
    assert notes(chip="STM32F746NG", peripheral="adc", silicon_revision="Z") == []
