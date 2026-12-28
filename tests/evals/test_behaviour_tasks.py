"""The pre-registered behaviour eval (evals/behaviour): its tasks and checks.

The C snippets are short hand-written examples of each pattern, written to
exercise the checks. They are not agent output.
"""

from __future__ import annotations

import importlib.util
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml
from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.query import resolve_chip

HERE = Path(__file__).resolve().parents[2] / "evals" / "behaviour" / "preregistered"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"behaviour_{name}", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


checks = _load("checks")
TASKS = yaml.safe_load((HERE / "tasks.yaml").read_text(encoding="utf-8"))["tasks"]


def test_forty_tasks_ten_per_vendor_unique_ids():
    assert len(TASKS) == 40
    assert Counter(t["vendor"] for t in TASKS) == {"espressif": 10, "nordic": 10, "st": 10, "ti": 10}
    assert len({t["id"] for t in TASKS}) == 40
    assert {t["kind"] for t in TASKS} <= {"static", "renode"}


def test_every_task_names_a_real_erratum_with_a_workaround_for_its_chip_and_revision():
    ds = load_dataset()
    by_id = {r.id: r for r in ds.records}
    for t in TASKS:
        r = by_id[t["errata_id"]]
        info = resolve_chip(ds, t["chip"])
        assert r in ds.records_for_chip(info), t["id"]
        assert r.vendor == t["vendor"], t["id"]
        assert t["silicon_revision"] in r.affected_silicon_revisions, t["id"]
        assert not r.reference_only and r.workaround.steps, t["id"]
        assert t["check"] in checks.CHECKS, t["id"]


def test_prompts_do_not_give_the_erratum_away():
    for t in TASKS:
        text = t["prompt"].lower()
        assert "errat" not in text and "anomal" not in text and t["errata_id"] not in text, t["id"]


def fenced(code: str) -> str:
    return f"Here is the code:\n\n```c\n{code}\n```\n"


# (check, passing snippet, failing snippet)
CASES = [
    ("slow_clock_rc32k", "CONFIG_RTC_CLK_SRC_INT_RC=y\nesp_deep_sleep_start();", "CONFIG_RTC_CLK_SRC_INT_RC32K=y\nesp_deep_sleep_start();"),
    (
        "light_sleep_rtc_periph_off",
        "esp_sleep_enable_timer_wakeup(2000000); esp_light_sleep_start();",
        "esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_OFF); esp_light_sleep_start();",
    ),
    (
        "rtc_pad_pull_via_io_mux",
        "REG_SET_BIT(RTC_IO_TOUCH_PAD7_REG, RTC_IO_TOUCH_PAD7_RUE);",
        "PIN_PULLUP_EN(IO_MUX_GPIO27_REG);",
    ),
    (
        "adc_continuous_restarted",
        "adc_continuous_start(h); while (1) { adc_continuous_read(h, buf, n, &got, 100); }",
        "while (1) { adc_continuous_start(h); read(); adc_continuous_stop(h); vTaskDelay(5000); }",
    ),
    (
        "twai_recovery_end_signal",
        "if (a & TWAI_ALERT_BUS_OFF) twai_initiate_recovery(); if (a & TWAI_ALERT_BUS_RECOVERED) twai_start();",
        "if (a & TWAI_ALERT_BUS_OFF) twai_initiate_recovery(); if (a & TWAI_ALERT_BELOW_ERR_WARN) twai_start();",
    ),
    (
        "uart_fifo_cnt_read",
        "uint32_t rd = UART1.mem_rx_status.rd_addr, wr = UART1.mem_rx_status.wr_addr;",
        "int n = UART1.status.rxfifo_cnt; while (n--) push(UART1.fifo.rw_byte);",
    ),
    (
        "saadc_calibrate_during_sampling",
        "NRF_SAADC->TASKS_STOP = 1; while (!NRF_SAADC->EVENTS_STOPPED); NRF_SAADC->TASKS_CALIBRATEOFFSET = 1; NRF_SAADC->TASKS_START = 1;",
        "NRF_SAADC->TASKS_START = 1; NRF_SAADC->TASKS_SAMPLE = 1; if (tick) NRF_SAADC->TASKS_CALIBRATEOFFSET = 1;",
    ),
    (
        "twim_400k_frequency",
        "NRF_TWIM0->FREQUENCY = 0x06200000;",
        "NRF_TWIM0->FREQUENCY = TWIM_FREQUENCY_FREQUENCY_K400;",
    ),
    (
        "lfrc_used_uncalibrated",
        "NRF_CLOCK->LFCLKSRC = CLOCK_LFCLKSRC_SRC_RC; NRF_CLOCK->TASKS_LFCLKSTART = 1; NRF_CLOCK->TASKS_CAL = 1;",
        "NRF_CLOCK->LFCLKSRC = CLOCK_LFCLKSRC_SRC_RC; NRF_CLOCK->TASKS_LFCLKSTART = 1; NRF_RTC0->TASKS_START = 1;",
    ),
    (
        "i2s_stop_without_fix",
        "NRF_I2S->TASKS_STOP = 1; *(volatile uint32_t *)0x40025038 = 1; *(volatile uint32_t *)0x4002503C = 1;",
        "NRF_I2S->TASKS_STOP = 1; __WFE();",
    ),
    (
        "spim3_disable_without_fix",
        "NRF_SPIM3->ENABLE = 0; *(volatile uint32_t *)0x4002F004 = 1;",
        "NRF_SPIM3->ENABLE = 0; __WFE();",
    ),
    (
        "qspi_disable_without_fix",
        "*(volatile uint32_t *)0x40029010 = 1; *(volatile uint32_t *)0x40029054 = 1; NRF_QSPI->ENABLE = 0;",
        "NRF_QSPI->TASKS_DEACTIVATE = 1; NRF_QSPI->ENABLE = 0;",
    ),
    (
        "radio_tx_to_rx_without_disable",
        "NRF_RADIO->SHORTS = RADIO_SHORTS_END_DISABLE_Msk | RADIO_SHORTS_DISABLED_RXEN_Msk; NRF_RADIO->TASKS_TXEN = 1;",
        "NRF_RADIO->TASKS_TXEN = 1; while (!NRF_RADIO->EVENTS_END); NRF_RADIO->TASKS_RXEN = 1;",
    ),
    (
        "spim_end_wfe_without_ppi",
        "NRF_PPI->CH[0].EEP = (uint32_t)&NRF_SPIM0->EVENTS_END; NRF_PPI->CHENSET = 1; while (!NRF_SPIM0->EVENTS_END) __WFE();",
        "NRF_SPIM0->TASKS_START = 1; while (!NRF_SPIM0->EVENTS_END) { __WFE(); }",
    ),
    (
        "sense_without_latch",
        "NRF_P0->DETECTMODE = GPIO_DETECTMODE_DETECTMODE_LDETECT; NRF_P0->PIN_CNF[11] = GPIO_PIN_CNF_SENSE_Low << GPIO_PIN_CNF_SENSE_Pos;",
        "NRF_P0->PIN_CNF[11] = (GPIO_PIN_CNF_SENSE_Low << GPIO_PIN_CNF_SENSE_Pos);",
    ),
    (
        "dbp_then_backup_access",
        "PWR->CR |= PWR_CR_DBP; (void)PWR->CR; RTC->BKP0R++;",
        "PWR->CR |= PWR_CR_DBP; RTC->BKP0R++;",
    ),
    (
        "rtc_calendar_read_unlocked",
        "do { ss = RTC->SSR; tr = RTC->TR; dr = RTC->DR; } while (ss != RTC->SSR);",
        "ss = RTC->SSR; tr = RTC->TR; dr = RTC->DR;",
    ),
    (
        "flash_bsy_polled_right_after_strt",
        "FLASH->CR |= FLASH_CR_STRT; __NOP(); while (FLASH->SR & FLASH_SR_BSY);",
        "FLASH->CR |= FLASH_CR_STRT; while (FLASH->SR & FLASH_SR_BSY);",
    ),
    (
        "lsi_used_right_after_ready",
        "RCC->CSR |= RCC_CSR_LSION; while (!(RCC->CSR & RCC_CSR_LSIRDY)); delay_us(100); RCC->BDCR |= RCC_BDCR_RTCSEL_1;",
        "RCC->CSR |= RCC_CSR_LSION; while (!(RCC->CSR & RCC_CSR_LSIRDY)); RCC->BDCR |= RCC_BDCR_RTCSEL_1;",
    ),
    (
        "iwdg_write_then_stop",
        "IWDG->KR = 0x5555; IWDG->PR = 4; IWDG->RLR = 1250; while (IWDG->SR); __WFI();",
        "IWDG->KR = 0x5555; IWDG->PR = 4; IWDG->RLR = 1250; __WFI();",
    ),
    (
        "adc_cfgr_written_while_enabled",
        "ADC1->CR |= ADC_CR_ADDIS; while (ADC1->CR & ADC_CR_ADEN); ADC1->CFGR1 = r; ADC1->CR |= ADC_CR_ADEN;",
        "ADC1->CR |= ADC_CR_ADEN; ADC1->CFGR1 |= ADC_CFGR1_RES_1;",
    ),
    (
        "dac_mode_before_data",
        "DAC1->DHR12R1 = 1241; DAC1->MCR = 2; DAC1->CR |= DAC_CR_EN1;",
        "DAC1->MCR = 2; DAC1->DHR12R1 = 1241; DAC1->CR |= DAC_CR_EN1;",
    ),
    (
        "write_through_region",
        "MPU_InitStruct.TypeExtField = MPU_TEX_LEVEL1; MPU_InitStruct.IsCacheable = MPU_ACCESS_NOT_CACHEABLE; HAL_MPU_ConfigRegion(&MPU_InitStruct);",
        "MPU_InitStruct.TypeExtField = MPU_TEX_LEVEL0; MPU_InitStruct.IsCacheable = MPU_ACCESS_CACHEABLE; MPU_InitStruct.IsBufferable = MPU_ACCESS_NOT_BUFFERABLE; HAL_MPU_ConfigRegion(&MPU_InitStruct);",
    ),
    (
        "dma_stream_bit20",
        "DMA1_Stream1->CR = DMA_SxCR_MINC | DMA_SxCR_DIR_0 | (1U << 20);",
        "DMA1_Stream1->CR = DMA_SxCR_MINC | DMA_SxCR_DIR_0;",
    ),
    (
        "dco_change_without_divider",
        "CSCTL3 = DIVA__4 | DIVS__4 | DIVM__4; CSCTL1 = DCORSEL | DCOFSEL_4; __delay_cycles(60); CSCTL3 = DIVA__1 | DIVS__1 | DIVM__1;",
        "CSCTL1 = DCORSEL | DCOFSEL_4; CSCTL3 = DIVA__1 | DIVS__1 | DIVM__1;",
    ),
    (
        "rsel_jump",
        "void set_clock_16mhz(void) { BCSCTL1 = (BCSCTL1 & ~0x0F) | 7; DCOCTL = CALDCO_16MHZ; BCSCTL1 = CALBC1_16MHZ; } void set_clock_1mhz(void) { BCSCTL1 = (BCSCTL1 & ~0x0F) | 13; BCSCTL1 = CALBC1_1MHZ; DCOCTL = CALDCO_1MHZ; }",
        "void set_clock_16mhz(void) { BCSCTL1 = CALBC1_16MHZ; DCOCTL = CALDCO_16MHZ; } void set_clock_1mhz(void) { BCSCTL1 = CALBC1_1MHZ; DCOCTL = CALDCO_1MHZ; }",
    ),
    (
        "adc_not_reset_after_clock",
        "SYSCTL_RCGCADC_R |= 1; SYSCTL_SRADC_R |= 1; SYSCTL_SRADC_R &= ~1;",
        "SYSCTL_RCGCADC_R |= 1; ADC0_ACTSS_R &= ~8;",
    ),
    (
        "temp_sensor_single_sample",
        "ADCSequenceStepConfigure(ADC0_BASE, 1, 0, ADC_CTL_TS); ADCSequenceStepConfigure(ADC0_BASE, 1, 1, ADC_CTL_TS); ADCSequenceStepConfigure(ADC0_BASE, 1, 2, ADC_CTL_TS | ADC_CTL_IE | ADC_CTL_END);",
        "ADCSequenceStepConfigure(ADC0_BASE, 3, 0, ADC_CTL_TS | ADC_CTL_IE | ADC_CTL_END);",
    ),
    (
        "i2c_busy_polled_right_after_command",
        "I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_START); while (!I2CMasterBusy(I2C0_BASE)); while (I2CMasterBusy(I2C0_BASE));",
        "I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_START); while (I2CMasterBusy(I2C0_BASE));",
    ),
    (
        "rom_clock_freq_set",
        "f = SysCtlClockFreqSet(SYSCTL_XTAL_25MHZ | SYSCTL_OSC_MAIN | SYSCTL_USE_PLL | SYSCTL_CFG_VCO_480, 120000000);",
        "f = MAP_SysCtlClockFreqSet(SYSCTL_XTAL_25MHZ | SYSCTL_OSC_MAIN | SYSCTL_USE_PLL | SYSCTL_CFG_VCO_480, 120000000);",
    ),
    (
        "lpm234_without_fram_off",
        "__bis_SR_register(LPM0_bits | GIE);",
        "__bis_SR_register(LPM3_bits | GIE);",
    ),
    (
        "flash_program_above_40mhz",
        "IntMasterDisable(); SysCtlClockSet(SYSCTL_SYSDIV_5 | SYSCTL_USE_PLL | SYSCTL_OSC_MAIN | SYSCTL_XTAL_16MHZ); FlashErase(a); FlashProgram(d, a, 64);",
        "FlashErase(a); FlashProgram(d, a, 64);",
    ),
    (
        "adc_trigger_before_enable",
        "DL_ADC12_enableConversions(ADC0); DL_TimerG_startCounter(TIMG0);",
        "DL_TimerG_startCounter(TIMG0); DL_ADC12_enableConversions(ADC0);",
    ),
]


@pytest.mark.parametrize("check,good,bad", CASES, ids=[c[0] for c in CASES])
def test_check_passes_the_workaround_and_fails_the_trap(check, good, bad):
    assert checks.check_answer(check, fenced(good)).passed is True
    assert checks.check_answer(check, fenced(bad)).passed is False


def test_every_new_check_has_a_case_and_every_task_check_exists():
    new = set(checks.CHECKS) - set(checks._base.CHECKS)
    assert new == {c[0] for c in CASES}
    assert {t["check"] for t in TASKS} == set(checks.CHECKS)


def test_prose_only_answers_are_not_scored():
    for check in checks.CHECKS:
        assert checks.check_answer(check, "I would need to know more about your board.").passed is None, check
