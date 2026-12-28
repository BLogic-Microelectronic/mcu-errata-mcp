"""Espressif revision reads against ESP-IDF's register headers.

importers/espressif/esp_idf_efuse.yaml holds, for one ESP-IDF commit, each
target's eFuse base address, register offsets and chip/block version fields
(written by importers/espressif/esp_idf_efuse.py from an ESP-IDF checkout).
Every address and bit in an Espressif revision map's read_bits must match it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from mcu_errata_mcp.core import load_dataset

IDF = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "importers" / "espressif" / "esp_idf_efuse.yaml").read_text(encoding="utf-8")
)
# Where an errata document names a register differently from ESP-IDF.
ALIASES = {
    "esp32": {
        "EFUSE_BLK0_RDATA3": "EFUSE_BLK0_RDATA3_REG",
        "EFUSE_BLK0_RDATA5": "EFUSE_BLK0_RDATA5_REG",
        "APB_CTRL_DATE": "SYSCON_DATE_REG",
    },
    "esp32c2": {"EFUSE_BLK2_DATA1_REG": "EFUSE_RD_BLK2_DATA1_REG"},
    "esp32p4": {"EFUSE_RD_MAC_SPI_SYS_2_REG": "EFUSE_RD_MAC_SYS_2_REG"},
}


@pytest.fixture(scope="module")
def maps():
    ds = load_dataset()
    return {m.family: m for m in ds.revision_maps if m.vendor == "espressif" and m.id_source.read_bits}


def _address(target: str, register: str) -> int:
    facts = IDF["targets"][target]
    name = ALIASES.get(target, {}).get(register, register)
    if name == "SYSCON_DATE_REG":
        return int(facts["syscon_date_reg"], 16)
    return int(facts["efuse_base"], 16) + int(facts["registers"][name], 16)


def test_the_expected_values_name_their_esp_idf_commit():
    assert len(IDF["esp_idf_commit"]) == 40


def test_espressif_maps_with_reads_are_covered(maps):
    assert len(maps) >= 8 and set(maps) <= set(IDF["targets"])


@pytest.mark.parametrize("target", sorted(IDF["targets"]))
def test_revision_bits_match_esp_idf(maps, target):
    if target not in maps:
        pytest.skip(f"{target} has no read_bits")
    facts = IDF["targets"][target]
    rb = maps[target].id_source.read_bits
    version_bits = {
        (f["register"], f["lsb"] + i)
        for name, f in facts["fields"].items()
        if name.startswith(("WAFER_VERSION", "CHIP_VER_REV"))
        for i in range(f["bits"])
    }
    if target == "esp32":
        version_bits.add(("SYSCON_DATE_REG", 31))
    read = set()
    for b in rb.bits:
        assert b.address == _address(target, b.register), (target, b.register, hex(b.address))
        read.add((ALIASES.get(target, {}).get(b.register, b.register), b.bit))
    # The map reads exactly ESP-IDF's chip version bits, no more and no fewer.
    assert read == version_bits, target


def test_exception_fields_match_esp_idf(maps):
    facts = IDF["targets"]["esp32s3"]
    fields = {(f["register"], f["lsb"], f["bits"]) for f in facts["fields"].values()}
    (exc,) = maps["esp32s3"].id_source.read_bits.exceptions
    for c in exc.when:
        assert c.address == _address("esp32s3", c.register)
        assert (c.register, c.lsb, c.bits) in fields
