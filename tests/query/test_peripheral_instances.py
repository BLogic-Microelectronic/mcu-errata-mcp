"""Numbered and vendor-specific peripheral names (review of main e4cdbe9e, item 1).

"I2C1", "HRTIM1", "GPIOA" or "PA8" name an instance, port or pin of a block,
and errata are filed under the block. Each must return every erratum the plain
name returns, on the bundled data of every vendor that has such names.
"""

from __future__ import annotations

import pytest
from mcu_errata_mcp.core import load_dataset, read_peripheral_name
from mcu_errata_mcp.core.tools import make_core_tools
from mcu_errata_mcp.query import make_query_tools
from mcu_errata_mcp.query.peripherals import expand_name


@pytest.fixture(scope="module")
def real():
    ds = load_dataset()
    return make_query_tools(ds), make_core_tools(ds)


# (chip, name as an agent writes it, plain name) on the bundled data.
CASES = [
    ("STM32F407VG", "I2C1", "i2c"),
    ("STM32F407VG", "USART2", "usart"),
    ("STM32F407VG", "SPI1", "spi"),
    ("STM32F407VG", "TIM1", "timer"),
    ("STM32F407VG", "GPIOA", "gpio"),
    ("STM32F407VG", "PA8", "gpio"),
    ("STM32G474", "HRTIM1", "timer"),
    ("STM32U575", "GPDMA1", "dma"),
    ("ESP32", "GPIO36", "gpio"),
    ("ESP32", "UART1", "uart"),
    ("nRF52840", "TWIM1", "i2c"),
    ("nRF5340", "SPIM4", "spi"),
    ("MIMXRT1062", "FLEXCAN1", "can"),
    ("MIMXRT1062", "LPSPI3", "spi"),
    ("RP2040", "GPIO25", "gpio"),
    ("RP2040", "ADC0", "adc"),
    ("MSP430F5529", "PMM", "power"),
    ("MSP430F5529", "UCS", "clock"),
    ("MSP430FR5969", "TA0", "timer"),
    ("MSPM0G3507", "TIMG0", "timer"),
    ("MSPM0G3507", "UART0", "uart"),
    ("TM4C123GH6PM", "SSI0", "spi"),
]


@pytest.mark.parametrize("chip,name,plain", CASES)
def test_a_numbered_or_vendor_name_returns_every_erratum_of_the_plain_name(
    real, chip, name, plain
):
    query, _ = real
    plain_ids = {e["id"] for e in query["check_before_coding"](chip, plain)["errata"]}
    assert plain_ids, f"{chip} has no {plain} errata: pick another case"
    answer = query["check_before_coding"](chip, name)
    assert {e["id"] for e in answer["errata"]} == plain_ids
    assert answer.get("peripheral_recognized", True)


@pytest.mark.parametrize(
    "chip,name,plain",
    [("STM32F407VG", "I2C1", "i2c"), ("MIMXRT1062", "FLEXCAN1", "can"), ("ESP32", "GPIO36", "gpio")],
)
def test_get_errata_reads_numbered_names_too(real, chip, name, plain):
    _, core = real
    plain_ids = {e["id"] for e in core["get_errata"](chip, peripheral=plain)["errata"]}
    answer = core["get_errata"](chip, peripheral=name)
    assert plain_ids and {e["id"] for e in answer["errata"]} == plain_ids
    assert answer["peripheral"] == plain


def test_search_errata_requires_the_block_of_a_numbered_name(real):
    query, _ = real
    answer = query["search_errata"]("I2C1 busy flag", chip="STM32F407VG")
    assert answer["count"] >= 1
    assert all(e["peripheral"] == "i2c" for e in answer["results"])


def test_records_tagged_with_the_instance_come_first(real):
    query, _ = real
    answer = query["check_before_coding"]("ESP32-S3", "ADC2")
    assert "adc2" in answer["errata"][0]["id"]


def test_an_unknown_name_is_not_answered_as_no_errata(real):
    query, core = real
    answer = query["check_before_coding"]("STM32F407VG", "frobnicator")
    assert answer["count"] == 0
    assert answer["peripheral_recognized"] is False
    assert "i2c" in answer["notes"][-1]
    assert not any(n.startswith("No errata") for n in answer["notes"])
    got = core["get_errata"]("STM32F407VG", peripheral="frobnicator")
    assert got["peripheral_recognized"] is False


@pytest.mark.parametrize("name", ["dma2d", "i2c", "i2s", "usb_otg_fs", "qspi"])
def test_names_that_end_in_digits_or_letters_stay_themselves(name):
    reading = read_peripheral_name(name)
    assert reading is not None and reading.how == "name"
    assert reading.canonical == (name,)


@pytest.mark.parametrize(
    "name,blocks",
    [
        ("I2C1", ("i2c",)),
        ("usart_2", ("usart",)),
        ("eUSCI_A0", ("usart", "spi")),
        ("UCA0", ("usart", "spi")),
        ("UCB1", ("spi", "i2c")),
        ("USCI_B0", ("spi", "i2c")),
        ("usci", ("usart", "spi", "i2c")),
        ("GPIO_B", ("gpio",)),
        ("PC13", ("gpio",)),
        ("UARTE0", ("usart",)),
        ("TIMA1", ("timer",)),
    ],
)
def test_instance_and_umbrella_names(name, blocks):
    assert read_peripheral_name(name).canonical == blocks
    assert expand_name(name).how in {"instance", "umbrella", "name"}


@pytest.mark.parametrize(
    "chip,name,blocks",
    [
        ("MSP430F5529", "UCA0", {"usart", "spi"}),
        ("MSP430F5529", "UCB0", {"spi", "i2c"}),
        ("MSP430FR5969", "UCA1", {"usart", "spi"}),
    ],
)
def test_msp430_usci_module_names(real, chip, name, blocks):
    """UCAx modules are UART and SPI, UCBx modules SPI and I2C (maintainer, 2026-12-28)."""
    query, core = real
    expected = set()
    for b in blocks:
        expected |= {e["id"] for e in query["check_before_coding"](chip, b)["errata"]}
    answer = query["check_before_coding"](chip, name)
    assert expected and {e["id"] for e in answer["errata"]} == expected
    assert set(answer["peripheral_read_as"]) == blocks
    got = core["get_errata"](chip, peripheral=name)
    assert {e["peripheral"] for e in got["errata"]} <= blocks
