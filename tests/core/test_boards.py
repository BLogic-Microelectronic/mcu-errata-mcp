"""data/boards.yaml: board names stand for the chip their definition names."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from mcu_errata_mcp.core import DataValidationError, load_dataset
from mcu_errata_mcp.core.resolve import resolve_chip

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "data"


@pytest.fixture(scope="module")
def dataset():
    return load_dataset()


@pytest.mark.parametrize(
    ("board", "family", "part"),
    [
        ("nucleo_f401re", "stm32f4", "STM32F401xE"),
        ("NUCLEO_H743ZI", "stm32h7", None),
        ("nrf52840dk/nrf52840/ns", "nrf52", "nRF52840"),
        ("nrf52dk/nrf52832", "nrf52", "nRF52832"),
        ("lpmsp430g2553", "msp430g2", "MSP430G2553"),
        ("lptm4c1294ncpdt", "tm4c129", None),
        ("frdm_k64f", "kinetisk", None),
        ("teensy40", "imxrt", "MIMXRT1062"),
    ],
)
def test_board_names_resolve(dataset, board, family, part):
    info = resolve_chip(dataset, board)
    assert info.family == family
    if part:
        assert part in info.part_numbers


def test_a_chip_name_wins_over_a_board_name(dataset):
    # PlatformIO's "lpc1768" board carries the LPC1768; the chip group answers either way.
    assert resolve_chip(dataset, "lpc1768").family == "lpc176x"


def test_every_board_is_pinned_and_p1(dataset):
    assert len(dataset.boards) >= 250
    ecosystems = {b.ecosystem for b in dataset.boards}
    assert ecosystems == {"zephyr", "platformio"}
    kinds = _build().KINDS
    # Zephyr boards are the P1 kinds; PlatformIO boards are every board whose
    # definition names a chip with data (review of main e4cdbe9e, item 6).
    for b in dataset.boards:
        if b.ecosystem == "zephyr":
            assert any(p.search(b.id) or (b.name and p.search(b.name)) for p in kinds.values()), b.id
    for b in dataset.boards:
        repo = "zephyrproject-rtos/zephyr" if b.ecosystem == "zephyr" else "platformio/platform-"
        assert b.source_url.startswith(f"https://github.com/{repo}"), b.id


def _build():
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "importers" / "boards" / "build_boards.py"
    spec = importlib.util.spec_from_file_location("build_boards", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "board,family",
    [
        ("bluepill_f103c8", "stm32f1"),
        ("blackpill_f411ce", "stm32f4"),
        ("esp32doit-devkit-v1", "esp32"),
        ("seeed_xiao_esp32s3", "esp32s3"),
        ("nano33ble", "nrf52"),
    ],
)
def test_platformio_boards_beyond_the_p1_kinds(dataset, board, family):
    assert resolve_chip(dataset, board).family == family, board


def test_plan_board_kinds_and_full_names(dataset):
    for query, family in [
        ("pico", "rp2040"), ("rpi_pico2", "rp2350"), ("Raspberry Pi Pico 2", "rp2350"),
        ("esp32dev", "esp32"), ("esp32-s3-devkitc-1", "esp32s3"), ("ESP32-DevKitC", "esp32"),
        ("teensy41", "imxrt"), ("lp_mspm0g3507", "mspm0g"), ("Nucleo F401RE", "stm32f4"),
    ]:
        assert resolve_chip(dataset, query).family == family, query


def _copy(tmp_path: Path, boards: str) -> Path:
    shutil.copytree(FIXTURES, tmp_path / "data")
    (tmp_path / "data" / "boards.yaml").write_text(boards)
    return tmp_path / "data"


def test_a_board_whose_chip_has_no_data_is_rejected(tmp_path):
    root = _copy(
        tmp_path,
        'kind: boards\nschema_version: "1"\nboards:\n'
        '  - id: "acme_board"\n    ecosystem: zephyr\n    chip: "NOPE123"\n'
        '    source_url: "https://github.com/acme/boards/blob/v1/acme.yml#L3"\n',
    )
    with pytest.raises(DataValidationError, match="NOPE123"):
        load_dataset(root)


def test_a_branch_link_is_rejected(tmp_path):
    root = _copy(
        tmp_path,
        'kind: boards\nschema_version: "1"\nboards:\n'
        '  - id: "acme_board"\n    ecosystem: zephyr\n    chip: "NOPE123"\n'
        '    source_url: "https://github.com/acme/boards/blob/main/acme.yml#L3"\n',
    )
    with pytest.raises(DataValidationError, match="points at branch 'main'"):
        load_dataset(root)


def test_a_board_with_several_socs_needs_its_qualifier(dataset):
    # Zephyr's nRF52 DK carries the nRF52805, nRF52810 or nRF52832: the name alone picks none.
    with pytest.raises(Exception):
        resolve_chip(dataset, "nrf52dk")
    # nRF52840 DK in nRF52811 emulation is the nRF52811, not the nRF52840.
    assert resolve_chip(dataset, "nrf52840dk/nrf52811").part_numbers == ("nRF52811",)
