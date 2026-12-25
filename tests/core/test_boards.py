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
        ("mimxrt1060_evk", "imxrt", "MIMXRT1062"),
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
    assert len(dataset.boards) >= 300
    ecosystems = {b.ecosystem for b in dataset.boards}
    assert ecosystems == {"zephyr", "platformio"}
    families = {resolve_chip(dataset, b.chip).family for b in dataset.boards}
    assert families <= {
        "stm32f1", "stm32f3", "stm32f4", "stm32f7", "stm32h7", "stm32l0", "stm32l4", "stm32wb",
        "nrf52", "imxrt", "kinetisk", "lpc176x", "mcxn",
        "msp430g2", "tm4c123", "tm4c129", "msp430fr2355", "msp430fr5994", "msp430f5529",
    }
    for b in dataset.boards:
        repo = "zephyrproject-rtos/zephyr" if b.ecosystem == "zephyr" else "platformio/platform-"
        assert b.source_url.startswith(f"https://github.com/{repo}"), b.id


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
    # nRF52840 DK in nRF52811 emulation is not the nRF52840.
    with pytest.raises(Exception):
        resolve_chip(dataset, "nrf52840dk/nrf52811")
