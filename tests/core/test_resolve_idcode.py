"""Whole DBGMCU_IDCODE values (review of main e4cdbe9e, item 9)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.core.resolve import IdcodeDeviceMismatchError, resolve_chip, resolve_revision
from mcu_errata_mcp.core.schema import SCHEMA_VERSION


@pytest.fixture(scope="module")
def ds():
    return load_dataset()


@pytest.mark.parametrize("value", ["0x10076413", "IDCODE 0x10076413", "0x1007"])
def test_a_whole_idcode_gives_rev_id_from_its_upper_16_bits(ds, value):
    assert resolve_revision(ds, resolve_chip(ds, "STM32F407VG"), value).name == "2"


def test_an_idcode_of_another_chip_is_refused(ds):
    chip = next(c for c in ds.chips() if c.revision_map.device_id == "0x411")
    assert resolve_revision(ds, chip, "0x20010411").name == "Y"
    with pytest.raises(IdcodeDeviceMismatchError, match="DEV_ID 0x413"):
        resolve_revision(ds, chip, "0x20010413")


def test_a_whole_idcode_names_the_chip_group_with_its_dev_id(ds):
    assert resolve_chip(ds, "0x20010411").revision_map.device_id == "0x411"


def test_a_nordic_part_code_is_not_read_as_an_idcode(ds):
    assert resolve_chip(ds, "0x52840").family.startswith("nrf52")


def test_interface_md_names_the_schema_version_of_the_code():
    text = (Path(__file__).resolve().parents[2] / "INTERFACE.md").read_text(encoding="utf-8")
    assert re.search(rf"^# Core interface \(schema v{re.escape(SCHEMA_VERSION)}\)", text, re.M)
    assert f'`SCHEMA_VERSION` is `"{SCHEMA_VERSION}"`' in text
