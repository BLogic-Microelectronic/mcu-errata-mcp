"""get_revision_check writes C only for maps whose id_source.read (P25) a vendor
document confirms, and that C compiles freestanding."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from mcu_errata_mcp.core import DataValidationError, load_dataset
from mcu_errata_mcp.query import resolve_chip
from mcu_errata_mcp.query.revision_check import c_code, revision_check

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "data"


@pytest.fixture(scope="module")
def dataset():
    return load_dataset()


def _chips_with_read(ds):
    return [c for c in ds.chips() if c.revision_map.id_source.read is not None]


def _chips_with_code(ds):
    ids = [c.revision_map.id_source for c in ds.chips()]
    return [c for c, i in zip(ds.chips(), ids) if i.read is not None or i.read_bits is not None]


def test_maps_with_a_read_give_code(dataset):
    chips = _chips_with_read(dataset)
    assert len(chips) >= 10
    for chip in chips:
        out = revision_check(dataset, chip.part_numbers[0])
        assert out["status"] == "code" and out["code"], chip.key
        read = chip.revision_map.id_source.read
        assert f"0x{read.address:08X}UL" in out["code"]
        assert out["source"]["document_id"] == read.document_id
        assert out["source"]["section"] == read.section


def test_maps_without_a_read_give_no_code(dataset):
    out = revision_check(dataset, "STM32L053R8")
    assert out["status"] == "no_verified_register" and out["code"] is None
    assert out["read_from"] == "DBGMCU_IDCODE, REV_ID"
    assert "source" not in out


def test_stm32_field_and_shared_values(dataset):
    code = revision_check(dataset, "STM32F373CC")["code"]
    assert "0xE0042000UL" in code and ">> 16) & 0xFFFFUL" in code and "RM0313 rev 7, section 31.6.1" in code
    out = revision_check(dataset, "STM32F205RG")
    assert any("2 and 3" in n for n in out["notes"])
    assert "2 and 3 both read 0x201F" in out["code"]


@pytest.mark.parametrize(
    ("chip", "rm", "section"),
    [
        ("STM32F407VG", "RM0090", "38.6.1"),
        ("STM32F429ZI", "RM0090", "38.6.1"),
        ("STM32F401RE", "RM0368", "23.6.1"),
        ("STM32F401CC", "RM0368", "23.6.1"),
        ("STM32F410RB", "RM0401", "26.6.1"),
        ("STM32F411CE", "RM0383", "23.6.1"),
        ("STM32F412ZG", "RM0402", "30.6.1"),
        ("STM32F413ZH", "RM0430", "34.6.1"),
        ("STM32F446RE", "RM0390", "33.6.1"),
        ("STM32F469NI", "RM0386", "37.6.1"),
    ],
)
def test_stm32f4_reads_come_from_the_reference_manual(dataset, chip, rm, section):
    # P29: the read cites the reference manual (read_source); the REV_ID
    # values stay those of the errata sheet in source.
    out = revision_check(dataset, chip)
    assert out["status"] == "code"
    assert (out["source"]["document_id"], out["source"]["section"]) == (rm, section)
    assert "0xE0042000UL" in out["code"] and ">> 16) & 0xFFFFUL" in out["code"]
    m = resolve_chip(dataset, chip).revision_map
    assert m.source.document_id.startswith("ES") and m.read_source.document_id == rm


@pytest.mark.parametrize(
    ("chip", "rm", "section", "address"),
    [
        ("STM32F100ZE", "RM0041", "25.6.1", "0xE0042000"),
        ("STM32F107VC", "RM0008", "31.6.1", "0xE0042000"),
        ("STM32F722ZE", "RM0431", "34.6.1", "0xE0042000"),
        ("STM32F746ZG", "RM0385", "40.6.1", "0xE0042000"),
        ("STM32F767ZI", "RM0410", "44.6.1", "0xE0042000"),
        ("STM32G031K8", "RM0444", "40.10.1; 2.2.2 Table 6", "0x40015800"),
        ("STM32G0B1RE", "RM0444", "40.10.1; 2.2.2 Table 6", "0x40015800"),
        ("STM32G030F6", "RM0454", "29.10.1; 2.2.2 Table 6", "0x40015800"),
        ("STM32G070RB", "RM0454", "29.10.1; 2.2.2 Table 6", "0x40015800"),
        ("STM32G431KB", "RM0440", "47.6.1", "0xE0042000"),
        ("STM32G474RE", "RM0440", "47.6.1", "0xE0042000"),
        ("STM32G491RE", "RM0440", "47.6.1", "0xE0042000"),
        ("STM32H723ZG", "RM0468", "65.5.7", "0x5C001000"),
        ("STM32H743ZI", "RM0433", "60.5.8", "0x5C001000"),
        ("STM32H745ZI", "RM0399", "63.5.8", "0x5C001000"),
        ("STM32H7A3ZI", "RM0455", "64.5.7", "0x5C001000"),
        ("STM32H7S3L8", "RM0477", "66.8, 66.8.1", "0x5C001000"),
        ("STM32H7P5II", "RM0533", "52.9, 52.9.1", "0x5C001000"),
        ("STM32L412KB", "RM0394", "47.6.1", "0xE0042000"),
        ("STM32L432KC", "RM0394", "47.6.1", "0xE0042000"),
        ("STM32L452RE", "RM0394", "47.6.1", "0xE0042000"),
        ("STM32L476RG", "RM0351", "48.6.1", "0xE0042000"),
        ("STM32L496ZG", "RM0351", "48.6.1", "0xE0042000"),
        ("STM32L4P5ZG", "RM0432", "57.6.1", "0xE0042000"),
        ("STM32L4R5ZI", "RM0432", "57.6.1", "0xE0042000"),
    ],
)
def test_more_stm32_reads_come_from_the_reference_manual(dataset, chip, rm, section, address):
    out = revision_check(dataset, chip)
    assert out["status"] == "code", chip
    assert (out["source"]["document_id"], out["source"]["section"]) == (rm, section)
    assert f"{address}UL" in out["code"] and ">> 16) & 0xFFFFUL" in out["code"]
    m = resolve_chip(dataset, chip).revision_map
    assert m.source.document_id.startswith("ES") and m.read_source.document_id == rm


@pytest.mark.parametrize("chip", ["STM32F103C8", "STM32F102CB", "STM32F103RE", "STM32F103C6", "STM32F103ZG"])
def test_stm32f1_groups_whose_sheet_says_firmware_reads_zero_get_no_code(dataset, chip):
    # RM0008 31.6.1 gives the register, but these errata sheets (section
    # 2.2.2) say user software reads DBGMCU_IDCODE as 0.
    out = revision_check(dataset, chip)
    assert out["status"] == "no_verified_register" and out["code"] is None
    assert any("reads the register as 0" in n for n in out["notes"])


@pytest.mark.parametrize(
    ("chip", "doc", "values"),
    [
        ("nRF52805", "nRF52805-PS", {"1": 0x41, "2": 0x42}),
        ("nRF52810", "nRF52810-PS", {"1": 0x41, "2": 0x44, "3": 0x45}),
        ("nRF52811", "nRF52811-PS", {"1": 0x41, "2": 0x42}),
        ("nRF52832", "nRF52832-PS", {"1": 0x42, "2": 0x45, "3": 0x47}),
    ],
)
def test_nrf52_reads_the_info_variant_letter(dataset, chip, doc, values):
    # The PS enumeration (e.g. nRF52832 AAG0 = 0x41414730) puts the build
    # code letter in bits 15:8 of FICR INFO.VARIANT; the macros are its ASCII code.
    out = revision_check(dataset, chip)
    assert out["status"] == "code"
    assert (out["source"]["document_id"], out["source"]["section"]) == (doc, "FICR, INFO.VARIANT")
    code = out["code"]
    assert "0x10000104UL" in code and ">> 8) & 0xFFUL" in code
    key = "MCU_ERRATA_" + chip.upper()
    for name, value in values.items():
        assert f"#define {key}_REV_{name} 0x{value:X}UL" in code
    if chip == "nRF52810":  # revision 1 also reads B (QFAA) or C (QCAA), P15
        assert f"#define {key}_REV_1_B 0x42UL" in code and f"#define {key}_REV_1_C 0x43UL" in code


@pytest.mark.parametrize("chip", ["nRF52820", "nRF52833", "nRF52840"])
def test_nrf52_without_info_variant_values_gets_no_code(dataset, chip):
    # Their Product Specifications list no INFO.VARIANT values, so the
    # letter's byte is not given there.
    out = revision_check(dataset, chip)
    assert out["status"] == "no_verified_register" and out["code"] is None


ESP_TRM = {
    "ESP32": ("ESP32-TRM", "0x3FF5A014UL"),
    "ESP32-C3": ("ESP-IDF-esp32c3", "0x60008858UL"),
    "ESP32-S3": ("ESP-IDF-esp32s3", "0x60007058UL"),
    "ESP32-C6": ("ESP32-C6-TRM", "0x600B0850UL"),
    "ESP32-H2": ("ESP32-H2-TRM", "0x600B0850UL"),
    "ESP32-C5": ("ESP32-C5-TRM", "0x600B484CUL"),
    "ESP32-C61": ("ESP32-C61-TRM", "0x600B484CUL"),
    "ESP32-S2": ("ESP32-S2-TRM", "0x3F41A054UL"),
    "ESP32-C2": ("ESP-IDF-esp32c2", "0x60008844UL"),
    "ESP32-P4": ("ESP-IDF-esp32p4", "0x5012D04CUL"),
}


def test_esp32c3_uses_the_esp_idf_efuse_base(dataset):
    # TRM v1.4 Table 3.3-3 says 0x6001_A000; ESP-IDF reg_base.h (8b02bb0) says
    # 0x60008800, which its drivers use; the map follows ESP-IDF (comm B-195).
    code = revision_check(dataset, "ESP32-C3")["code"]
    assert "0x60008850UL" in code and "0x60008858UL" in code and "0x6001A0" not in code


def test_esp32s3_eco0_reads_as_v0_0(dataset):
    # ESP-IDF 8b02bb0 hal/esp32s3/efuse_hal.c is_eco0(): minor low bits 0 and
    # eFuse block version v1.1 mean v0.0, whatever SYS_5[25:23] holds.
    out = revision_check(dataset, "ESP32-S3")
    code = out["code"]
    assert "#define MCU_ERRATA_ESP32_S3_EFUSE_RD_SYS_PART1_DATA4_REG_ADDR 0x6000706CUL" in code
    assert "MCU_ERRATA_ESP32_S3_EFUSE_RD_MAC_SPI_SYS_3_REG_ADDR >> 18) & 0x7UL) == 0UL" in code
    assert "MCU_ERRATA_ESP32_S3_EFUSE_RD_SYS_PART1_DATA4_REG_ADDR >> 0) & 0x3UL) == 1UL" in code
    assert "MCU_ERRATA_ESP32_S3_EFUSE_RD_MAC_SPI_SYS_3_REG_ADDR >> 24) & 0x7UL) == 1UL" in code
    assert "return MCU_ERRATA_ESP32_S3_REV_V0_0;" in code
    (exc,) = resolve_chip(dataset, "ESP32-S3").revision_map.id_source.read_bits.exceptions
    assert exc.revision == "v0.0" and exc.section == "hal/esp32s3/efuse_hal.c is_eco0()"


@pytest.mark.parametrize("chip", sorted(ESP_TRM))
def test_espressif_reads_the_efuse_bits_of_the_errata_table(dataset, chip):
    # P30: the errata document's eFuse bit table gives the bits and each
    # revision's pattern; the TRM gives the register addresses.
    trm, address = ESP_TRM[chip]
    out = revision_check(dataset, chip)
    assert out["status"] == "code"
    assert out["source"]["document_id"] == trm
    assert out["bits_source"]["document_id"].startswith("esp-chip-errata-")
    assert out["bits_source"]["section"] == "Chip Revision Identification, eFuse Bits"
    assert address in out["code"]
    m = resolve_chip(dataset, chip).revision_map
    rb = m.id_source.read_bits
    for r in m.revisions:
        pattern = dict(rb.values)[r.name]
        # The pattern is the table column; for all but the ESP32 it is
        # major and minor in binary.
        assert f"_REV_{r.name.upper().replace('.', '_')} 0x{int(pattern, 2):X}UL" in out["code"]


def test_esp32_major_bits_are_not_binary(dataset):
    # ESP32 Errata: v3.0 sets all three major bits (APB_CTRL_DATE[31],
    # EFUSE_BLK0_RDATA5[20], EFUSE_BLK0_RDATA3[15]); the code compares the
    # table's patterns, not major*100+minor.
    code = revision_check(dataset, "ESP32")["code"]
    assert "#define MCU_ERRATA_ESP32_REV_V3_0 0x1CUL" in code
    assert "#define MCU_ERRATA_ESP32_APB_CTRL_DATE_ADDR 0x3FF6607CUL" in code


@pytest.mark.parametrize("chip", ["ESP32-S31"])
def test_espressif_chips_whose_registers_the_trm_does_not_name_get_no_code(dataset, chip):
    out = revision_check(dataset, chip)
    assert out["status"] == "no_verified_register" and out["code"] is None


def test_rp2040_byte_read(dataset):
    code = revision_check(dataset, "RP2040")["code"]
    assert "*(volatile const uint8_t *)MCU_ERRATA_RP2040_REV_ADDR" in code
    assert "#define MCU_ERRATA_RP2040_REV_B2 0x3UL" in code


@pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc")
def test_code_compiles_freestanding(dataset, tmp_path):
    chips = _chips_with_code(dataset)
    assert any(c.revision_map.id_source.read_bits for c in chips)
    for chip in chips:
        src = tmp_path / "rev.c"
        name = c_code(chip).split("static inline uint32_t ")[1].split("(")[0]
        src.write_text(c_code(chip) + f"\nuint32_t use_it(void) {{ return {name}(); }}\n")
        result = subprocess.run(
            ["gcc", "-std=c99", "-ffreestanding", "-nostdlib", "-Wall", "-Wextra", "-Werror",
             "-pedantic", "-c", str(src), "-o", str(tmp_path / "rev.o")],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, (chip.key, result.stderr)


def _with_read(tmp_path, read_lines, version='"0.4"'):
    data = tmp_path / "data"
    shutil.copytree(FIXTURES, data)
    path = next(data.glob("*/*/revisions-*.yaml"))
    text = path.read_text(encoding="utf-8").replace('schema_version: "0.1"', f"schema_version: {version}")
    text = text.replace("  notes: Fake register used only by tests.\n",
                        "  notes: Fake register used only by tests.\n" + read_lines)
    path.write_text(text)
    return data


READ = """  read:
    address: "0x10000000"
    width: 32
    lsb: 16
    bits: 16
    document_id: FAKE-ES0001
    section: "1.1"
"""


READ_SOURCE = """read_source:
  document_id: FAKE-RM0001
  document_revision: "2"
  date: 2026-01-01
  title: Fake reference manual
  url: https://example.com/fake/FAKE-RM0001.pdf
  section: "9.1"
"""


def test_a_read_from_the_read_source(tmp_path):
    data = _with_read(tmp_path, READ.replace("FAKE-ES0001", "FAKE-RM0001"))
    path = next(data.glob("*/*/revisions-*.yaml"))
    path.write_text(path.read_text(encoding="utf-8") + READ_SOURCE)
    ds = load_dataset(data)
    m = ds.revision_maps[0]
    assert m.read_source.document_id == "FAKE-RM0001"
    out = revision_check(ds, m.part_numbers[0])
    assert out["source"] == {
        "document_id": "FAKE-RM0001",
        "document_revision": "2",
        "section": "1.1",
        "url": "https://example.com/fake/FAKE-RM0001.pdf",
    }


def test_a_read_source_needs_v04(tmp_path):
    data = _with_read(tmp_path, "", '"0.2"')
    path = next(data.glob("*/*/revisions-*.yaml"))
    path.write_text(path.read_text(encoding="utf-8") + READ_SOURCE)
    with pytest.raises(DataValidationError) as err:
        load_dataset(data)
    assert "/read_source" in str(err.value)


def test_a_read_loads_from_a_v04_file(tmp_path):
    ds = load_dataset(_with_read(tmp_path, READ))
    read = ds.revision_maps[0].id_source.read
    assert (read.address, read.width, read.lsb, read.bits) == (0x10000000, 32, 16, 16)


@pytest.mark.parametrize(
    "lines, version, message",
    [
        (READ, '"0.2"', "needs schema_version '0.4'"),
        (READ.replace("FAKE-ES0001", "OTHER-DOC"), '"0.4"', "neither source, id_value_source nor read_source"),
        (READ.replace("lsb: 16", "lsb: 20"), '"0.4"', "do not fit"),
        (READ.replace('"0x10000000"', '"0x10000002"'), '"0.4"', "not aligned"),
    ],
)
def test_a_bad_read_is_rejected(tmp_path, lines, version, message):
    with pytest.raises(DataValidationError) as err:
        load_dataset(_with_read(tmp_path, lines, version))
    assert message in str(err.value)


READ_BITS = """  read_bits:
    bits:
      - register: FAKE_HI
        address: "0x10000004"
        bit: 3
      - register: FAKE_LO
        address: "0x10000008"
        bit: 0
    values:
      "A": "00"
      "B": "01"
      "C": "11"
    document_id: FAKE-ES0001
    section: "1.1"
    bits_section: "1.2"
"""


def test_read_bits_load_and_give_code(tmp_path):
    ds = load_dataset(_with_read(tmp_path, READ_BITS))
    rb = ds.revision_maps[0].id_source.read_bits
    assert [(b.register, b.address, b.bit) for b in rb.bits] == [("FAKE_HI", 0x10000004, 3), ("FAKE_LO", 0x10000008, 0)]
    out = revision_check(ds, "ACME100xx")
    assert out["status"] == "code" and out["bits_source"]["section"] == "1.2"
    assert "#define MCU_ERRATA_ACME100XX_REV_C 0x3UL" in out["code"]
    assert "MCU_ERRATA_ACME100XX_FAKE_HI_ADDR >> 3) & 1UL) << 1)" in out["code"]


@pytest.mark.parametrize(
    "lines, version, message",
    [
        (READ_BITS, '"0.2"', "needs schema_version '0.4'"),
        (READ_BITS.replace('"C": "11"', '"C": "111"'), '"0.4"', "has 3 bits, bits lists 2"),
        (READ_BITS.replace('"C": "11"', '"D": "11"'), '"0.4"', "is not a revision of this map"),
        (READ_BITS.replace('"C": "11"', '"C": "01"'), '"0.4"', "reads the same bits as 'B'"),
        (READ_BITS.replace('"0x10000008"', '"0x1000000A"'), '"0.4"', "not aligned"),
        (READ_BITS.replace("FAKE-ES0001", "OTHER-DOC"), '"0.4"', "neither source, id_value_source nor read_source"),
        (READ + READ_BITS.replace("  read_bits:", "  read_bits:", 1), '"0.4"', "a map has read or read_bits, not both"),
    ],
)
def test_bad_read_bits_are_rejected(tmp_path, lines, version, message):
    with pytest.raises(DataValidationError) as err:
        load_dataset(_with_read(tmp_path, lines, version))
    assert message in str(err.value)


EXCEPTION = """    exceptions:
      - revision: A
        when:
          - register: FAKE_HI
            address: "0x10000004"
            lsb: 4
            bits: 2
            value: 1
        document_id: FAKE-ES0001
        section: "1.3"
"""


def test_read_bits_exception_gives_an_early_return(tmp_path):
    ds = load_dataset(_with_read(tmp_path, READ_BITS + EXCEPTION))
    code = revision_check(ds, "ACME100xx")["code"]
    assert "MCU_ERRATA_ACME100XX_FAKE_HI_ADDR >> 4) & 0x3UL) == 1UL) {" in code
    assert "return MCU_ERRATA_ACME100XX_REV_A;" in code


@pytest.mark.parametrize(
    "lines, message",
    [
        (EXCEPTION.replace("revision: A", "revision: Z"), "has no pattern in values"),
        (EXCEPTION.replace("value: 1", "value: 4"), "does not fit 2 bits"),
        (EXCEPTION.replace('"0x10000004"', '"0x10000010"'), "differs from the other uses of FAKE_HI"),
        (EXCEPTION.replace("        document_id: FAKE-ES0001", "        document_id: OTHER"), "neither source"),
    ],
)
def test_bad_read_bits_exceptions_are_rejected(tmp_path, lines, message):
    with pytest.raises(DataValidationError) as err:
        load_dataset(_with_read(tmp_path, READ_BITS + lines))
    assert message in str(err.value)
