"""Series and family names that name one chip group (review of main e4cdbe9e, item 4)."""

from __future__ import annotations

import pytest
from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.core.errors import UnknownChipError
from mcu_errata_mcp.core.resolve import FamilyNameError, resolve_chip, series_note
from mcu_errata_mcp.core.tools import make_core_tools


@pytest.fixture(scope="module")
def ds():
    return load_dataset()


@pytest.mark.parametrize(
    "name,part",
    [
        ("RP2350", "RP2350A"),
        ("RP2354", "RP2354A"),
        ("STM32WB55", "STM32WB55Cx"),
        ("STM32WB15", "STM32WB15CC"),
        ("MCXN947", "MCXN947VDFT"),
        ("MCXA156", "MCXA156VLH"),
    ],
)
def test_a_name_whose_parts_are_all_in_one_group_gets_that_group(ds, name, part):
    info = resolve_chip(ds, name)
    assert part in info.part_numbers
    note = series_note(ds, name, info)
    assert note and part in note
    answer = make_core_tools(ds)["get_errata"](name)
    assert answer["count"] > 0
    assert any("is not one part number" in n for n in answer["notes"])


def test_a_family_with_several_groups_is_still_refused(ds):
    with pytest.raises(FamilyNameError):
        resolve_chip(ds, "STM32F4")


def test_a_prefix_of_parts_in_several_groups_is_still_refused(ds):
    # STM32WB1 starts STM32WB10CC and STM32WB15CC, two groups.
    with pytest.raises(UnknownChipError):
        resolve_chip(ds, "STM32WB1")


@pytest.mark.parametrize("name", ["STM32F407VG", "STM32F407", "ESP32-S3", "nucleo_f401re"])
def test_part_numbers_boards_and_ids_get_no_series_note(ds, name):
    assert series_note(ds, name, resolve_chip(ds, name)) is None
