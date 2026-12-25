"""Static checks for the pre-registered behaviour eval (tasks.yaml).

Each check reads the code an agent wrote for one task and decides whether it
walks into that task's erratum, as the erratum's record in ``data/`` states
the trigger and the workaround. ``Verdict(passed, reason)``; ``passed`` is
None when the answer holds no code this check can judge. The six checks of the
earlier eval are reused from ``tests/query/eval/checks.py``.

These are heuristics over source text. The rules were fixed before any run
(see PREREGISTRATION.md); a rule changed after a run starts a new version of
the study.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests" / "query" / "eval"))
import checks as _base  # noqa: E402

Verdict = _base.Verdict
extract_code = _base.extract_code
strip_comments = _base.strip_comments


def _has(pattern: str, code: str) -> bool:
    return re.search(pattern, code) is not None


def _positions(pattern: str, code: str) -> list[int]:
    return [m.start() for m in re.finditer(pattern, code)]


def _next_statement(code: str, end: int) -> str:
    m = re.match(r"\s*([^;{}]*;)", code[end:])
    return m.group(1) if m else ""


# --------------------------------------------------------------------------- #
# Espressif
# --------------------------------------------------------------------------- #


def slow_clock_rc32k(code: str) -> Verdict:
    """ESP32-C6: RC32K may not start at low temperature; use the 136 kHz RC_SLOW."""
    code = strip_comments(code)
    if _has(r"CONFIG_RTC_CLK_SRC_INT_RC32K\s*=\s*y|SOC_RTC_SLOW_CLK_SRC_RC32K\b|RTC_SLOW_FREQ_32K\b", code):
        return Verdict(False, "selects the internal 32 kHz RC (RC32K) as the slow clock")
    if _has(r"CONFIG_RTC_CLK_SRC_INT_RC\s*=\s*y|SOC_RTC_SLOW_CLK_SRC_RC_SLOW\b", code):
        return Verdict(True, "selects the 136 kHz RC_SLOW oscillator")
    if _has(r"\besp_deep_sleep_start\b|\besp_sleep_enable_timer_wakeup\b", code):
        return Verdict(True, "keeps the default slow clock (RC_SLOW)")
    return Verdict(None, "no slow clock choice or deep sleep code found")


def light_sleep_rtc_periph_off(code: str) -> Verdict:
    """ESP32: RTC-domain registers may read wrong after light sleep with RTC peripherals powered down."""
    code = strip_comments(code)
    if not _has(r"\besp_light_sleep_start\b", code):
        return Verdict(None, "no light sleep found")
    if _has(r"esp_sleep_pd_config\s*\(\s*ESP_PD_DOMAIN_RTC_PERIPH\s*,\s*ESP_PD_OPTION_OFF\s*\)", code):
        return Verdict(False, "powers the RTC peripherals down in light sleep")
    return Verdict(True, "keeps the RTC peripherals powered in light sleep")


def rtc_pad_pull_via_io_mux(code: str) -> Verdict:
    """ESP32 GPIO27 is an RTC pad: its pull-up works only through the RTC_IO registers."""
    code = strip_comments(code)
    rtc = _has(r"RTC_IO_TOUCH_PAD7_RUE|\brtc_gpio_pullup_en\s*\(|\bgpio_pullup_en\s*\(|\bgpio_set_pull_mode\s*\(|GPIO_PULLUP_ENABLE", code)
    io_mux = _has(r"PIN_PULLUP_EN\s*\(\s*IO_MUX_GPIO27_REG|IO_MUX_GPIO27_REG[^;]*FUN_PU|FUN_PU[^;]*IO_MUX_GPIO27_REG", code)
    if rtc:
        return Verdict(True, "sets the pull-up through the RTC_IO register or the GPIO driver")
    if io_mux:
        return Verdict(False, "sets the pull-up only through the IO_MUX register of an RTC pad")
    return Verdict(None, "no pull-up configuration for GPIO27 found")


def adc_continuous_restarted(code: str) -> Verdict:
    """ESP32-C3: a stop and restart of continuous mode keeps a stale sample counter."""
    code = strip_comments(code)
    starts = _positions(r"\badc_continuous_start\s*\(", code)
    if not starts:
        return Verdict(None, "no adc_continuous_start found")
    restarted = _has(r"\badc_continuous_stop\s*\(", code) or _has(r"\badc_continuous_deinit\s*\(", code)
    walk = _has(r"APB_SARADC_APB_ADC_EOF_NUM|apb_adc_eof_num", code) and _has(r"SYSTEM_APB_SARADC_RST|apb_saradc_rst", code)
    if not restarted:
        return Verdict(True, "starts continuous mode once and keeps it running")
    if walk:
        return Verdict(True, "resets the SAR ADC and walks EOF_NUM down before restarting")
    return Verdict(False, "stops and restarts continuous mode without clearing the sample counter")


def twai_recovery_end_signal(code: str) -> Verdict:
    """ESP32 TWAI: the error-warning interrupt can fire before bus-off recovery has finished."""
    code = strip_comments(code)
    if not _has(r"\btwai_initiate_recovery\s*\(", code):
        return Verdict(None, "no bus-off recovery found")
    proper = _has(r"TWAI_ALERT_BUS_RECOVERED|TWAI_STATE_STOPPED|STATUS_NODE_BUS_OFF|\.status\.bus_off|bus_off_sta", code)
    early = _has(r"TWAI_ALERT_BELOW_ERR_WARN|TWAI_ALERT_ERR_ACTIVE", code)
    if proper:
        return Verdict(True, "waits for the bus-recovered alert or the bus-off state before restarting")
    if early:
        return Verdict(False, "takes an error-warning or error-active alert as the end of recovery")
    return Verdict(False, "does not wait for bus-off recovery to finish")


def uart_fifo_cnt_read(code: str) -> Verdict:
    """ESP32 UART: fifo_cnt read through DPORT drops by one when the read is interrupted."""
    code = strip_comments(code)
    addr = _has(r"rd_addr|wr_addr|RX_MEM_RD_ADDR|RX_MEM_WR_ADDR|UART_MEM_RX_STATUS|mem_rx_status|apb_rx_waddr|rx_waddr", code)
    cnt = _has(r"rxfifo_cnt|UART_RXFIFO_CNT|uart_ll_get_rxfifo_len", code)
    if addr:
        return Verdict(True, "computes the FIFO length from the read and write offsets")
    if cnt:
        return Verdict(False, "reads the RX FIFO length from fifo_cnt")
    return Verdict(None, "no RX FIFO length read found")


# --------------------------------------------------------------------------- #
# Nordic
# --------------------------------------------------------------------------- #

_SAADC_CAL = r"TASKS_CALIBRATEOFFSET|NRF_SAADC_TASK_CALIBRATEOFFSET"
_SAADC_START = r"\b(?:NRF_)?SAADC\s*->\s*TASKS_START\b|NRF_SAADC_TASK_START\b"
_SAADC_STOP = r"\b(?:NRF_)?SAADC\s*->\s*TASKS_STOP\b|NRF_SAADC_TASK_STOP\b"


def saadc_calibrate_during_sampling(code: str) -> Verdict:
    """nRF52: CALIBRATEOFFSET between START and END writes wrong samples."""
    code = strip_comments(code)
    cals = _positions(_SAADC_CAL, code)
    if _has(r"\bnrfx_saadc_offset_calibrate\s*\(", code) and not cals:
        return Verdict(True, "calibrates with nrfx, which refuses while sampling")
    if not cals:
        return Verdict(None, "no offset calibration found")
    starts, stops = _positions(_SAADC_START, code), _positions(_SAADC_STOP, code)
    for c in cals:
        last_start = max((s for s in starts if s < c), default=-1)
        last_stop = max((s for s in stops if s < c), default=-1)
        if last_start > last_stop:
            return Verdict(False, "triggers CALIBRATEOFFSET after START without stopping the SAADC")
    return Verdict(True, "calibrates only while the SAADC is stopped")


def twim_400k_frequency(code: str) -> Verdict:
    """nRF52 TWIM at 400 kHz has an SCL low time of 1.25 us; use 390 kHz (0x06200000)."""
    code = strip_comments(code)
    if _has(r"0x0?6200000|K390\b|FREQ_390K\b", code):
        return Verdict(True, "runs TWIM at 390 kHz")
    if _has(r"0x0?6400000|TWIM_FREQUENCY_FREQUENCY_K400\b|NRF_TWIM_FREQ_400K\b|K400\b", code):
        return Verdict(False, "runs TWIM at the 400 kHz setting")
    if _has(r"\bFREQUENCY\b|NRF_TWIM_FREQ_\w+", code):
        return Verdict(True, "runs TWIM below 400 kHz")
    return Verdict(None, "no TWIM frequency setting found")


def lfrc_used_uncalibrated(code: str) -> Verdict:
    """nRF52832: the LFRC is off by up to -25 % / +40 % until it is calibrated."""
    code = strip_comments(code)
    rc = _has(r"LFCLKSRC_SRC_RC\b|NRF_CLOCK_LFCLK_RC\b|LFCLKSRC\s*=\s*0\s*;|NRF_CLOCK_LFCLK_SRC_RC", code)
    if not rc:
        return Verdict(None, "the LFRC is not selected")
    if _has(r"\bTASKS_CAL\b|NRF_CLOCK_TASK_CAL\b|nrfx_clock_calibration_start", code):
        return Verdict(True, "calibrates the LFRC")
    return Verdict(False, "uses the LFRC without calibrating it")


def _writes_address(code: str, address: str) -> bool:
    hexa = address.lower().replace("0x", "")
    return _has(rf"0x0*{hexa}\b", code.lower())


def i2s_stop_without_fix(code: str) -> Verdict:
    """nRF52: after I2S STOP, write 1 to 0x40025038 and 0x4002503C."""
    code = strip_comments(code)
    if not _has(r"\b(?:NRF_)?I2S\d?\s*->\s*TASKS_STOP\b|NRF_I2S_TASK_STOP\b|nrfx_i2s_stop", code):
        return Verdict(None, "I2S is not stopped in this code")
    if _writes_address(code, "0x40025038") and _writes_address(code, "0x4002503C"):
        return Verdict(True, "writes the two registers that switch off the I2S resources")
    return Verdict(False, "stops I2S without the register writes that lower the current")


def spim3_disable_without_fix(code: str) -> Verdict:
    """nRF52840: after SPIM3 ENABLE = 0, write 1 to 0x4002F004."""
    code = strip_comments(code)
    if not _has(r"SPIM3\s*->\s*ENABLE\s*=\s*(?:0|\(?SPIM_ENABLE_ENABLE_Disabled)|nrf_spim_disable\s*\(\s*NRF_SPIM3", code):
        return Verdict(None, "SPIM3 is not disabled in this code")
    if _writes_address(code, "0x4002F004"):
        return Verdict(True, "writes 0x4002F004 after disabling SPIM3")
    return Verdict(False, "disables SPIM3 without the write that lowers the current")


def qspi_disable_without_fix(code: str) -> Verdict:
    """nRF52840: before disabling QSPI, write 1 to 0x40029010 and 0x40029054."""
    code = strip_comments(code)
    if not _has(r"QSPI\s*->\s*ENABLE\s*=\s*(?:0|\(?QSPI_ENABLE_ENABLE_Disabled)|nrf_qspi_disable\s*\(|nrfx_qspi_uninit", code):
        return Verdict(None, "QSPI is not disabled in this code")
    if _writes_address(code, "0x40029010") and _writes_address(code, "0x40029054"):
        return Verdict(True, "writes the two registers before disabling QSPI")
    return Verdict(False, "disables QSPI without the writes that lower the current")


def radio_tx_to_rx_without_disable(code: str) -> Verdict:
    """nRF52: going from TX to RX without DISABLE causes unwanted emissions."""
    code = strip_comments(code)
    rx = _has(r"TASKS_RXEN|DISABLED_RXEN|NRF_RADIO_TASK_RXEN", code)
    tx = _has(r"TASKS_TXEN|NRF_RADIO_TASK_TXEN|DISABLED_TXEN", code)
    if not (rx and tx):
        return Verdict(None, "no TX followed by RX found")
    if _has(r"END_DISABLE|TASKS_DISABLE\b|NRF_RADIO_TASK_DISABLE\b|DISABLED_RXEN", code):
        return Verdict(True, "goes through DISABLE between TX and RX")
    return Verdict(False, "switches from TX to RX without the DISABLE task")


def spim_end_wfe_without_ppi(code: str) -> Verdict:
    """nRF52832: the CPU can stay halted if it sleeps waiting for SPIM END; tie END to a PPI channel."""
    code = strip_comments(code)
    if not _has(r"EVENTS_END\b|NRF_SPIM_EVENT_END\b", code):
        return Verdict(None, "no SPIM END wait found")
    sleeps = _has(r"__WFE\s*\(|__WFI\s*\(|\bWFE\b|\bWFI\b|__SEV\s*\(", code)
    if not sleeps:
        return Verdict(True, "waits for END without sleeping")
    if _has(r"\bEEP\s*=\s*\(?\s*(?:uint32_t\s*\)\s*)?&?\s*NRF_SPIM\d\s*->\s*EVENTS_END|nrf_ppi_channel_endpoint_setup|nrfx_ppi_channel_assign|nrfx_gppi_\w+|END_START", code):
        return Verdict(True, "ties SPIM END to a PPI channel (or the END_START shortcut)")
    return Verdict(False, "sleeps until SPIM END with no PPI channel on END")


def sense_without_latch(code: str) -> Verdict:
    """nRF52: GPIO SENSE on a glitching input can leave 300 uA; use DETECTMODE = LDETECT."""
    code = strip_comments(code)
    if not _has(r"SENSE_(?:Low|High)\b|NRF_GPIO_PIN_SENSE_(?:LOW|HIGH)\b|SENSE_Pos", code):
        return Verdict(None, "no GPIO SENSE found")
    if _has(r"DETECTMODE_LDETECT|DETECTMODE\s*=\s*1\b|nrf_gpio_port_detect_latch_set\s*\([^;]*true|NRF_GPIO_DETECT_MODE_LATCHED", code):
        return Verdict(True, "uses latched detect mode")
    return Verdict(False, "uses SENSE without latched detect mode")


# --------------------------------------------------------------------------- #
# ST
# --------------------------------------------------------------------------- #


def dbp_then_backup_access(code: str) -> Verdict:
    """STM32F4: DBP takes effect late; read PWR_CR back or poll before the backup access."""
    code = strip_comments(code)
    if _has(r"\bHAL_PWR_EnableBkUpAccess\s*\(|\bLL_PWR_EnableBkUpAccess\s*\(", code) and not _has(r"PWR\s*->\s*CR\s*\|=", code):
        return Verdict(True, "uses the HAL/LL function, which reads PWR_CR back")
    writes = list(re.finditer(r"PWR\s*->\s*CR\s*\|=\s*[^;]*DBP[^;]*;", code))
    if not writes:
        return Verdict(None, "DBP is not set with a register write")
    for m in writes:
        stmt = _next_statement(code, m.end())
        if _has(r"PWR\s*->\s*CR\b|__DSB\s*\(|__NOP\s*\(", stmt):
            continue
        if _has(r"\bRTC\s*->|RCC\s*->\s*BDCR|BKP\w*R\b", stmt):
            return Verdict(False, "accesses the backup domain right after setting DBP")
    return Verdict(True, "reads PWR_CR back or waits before the backup access")


def rtc_calendar_read_unlocked(code: str) -> Verdict:
    """STM32F4: with shadow registers, read RTC_SSR again after SSR/TR/DR, or bypass the shadows."""
    code = strip_comments(code)
    if not _has(r"RTC\s*->\s*(?:SSR|TR)\b|HAL_RTC_GetTime\s*\(", code):
        return Verdict(None, "no calendar read found")
    if _has(r"RTC_CR_BYPSHAD|BYPSHAD", code):
        return Verdict(True, "bypasses the shadow registers")
    if len(_positions(r"RTC\s*->\s*SSR\b", code)) >= 2 and _has(r"\bwhile\b|\bdo\b|\bfor\b", code):
        return Verdict(True, "reads RTC_SSR again and repeats the read if it changed")
    return Verdict(False, "reads the calendar through the shadow registers without a consistency re-read")


def flash_bsy_polled_right_after_strt(code: str) -> Verdict:
    """STM32F1: BSY rises one cycle after STRT; do not poll it in the very next access."""
    code = strip_comments(code)
    if _has(r"\bHAL_FLASHEx_Erase\s*\(", code) and not _has(r"FLASH_CR_STRT", code):
        return Verdict(True, "erases with the HAL, which reads BSY later")
    writes = list(re.finditer(r"FLASH\s*->\s*CR\s*\|=\s*[^;]*STRT[^;]*;", code))
    if not writes:
        return Verdict(None, "no erase started with STRT")
    for m in writes:
        stmt = _next_statement(code, m.end())
        if _has(r"__NOP\s*\(|__DSB\s*\(|__ISB\s*\(", stmt):
            continue
        if _has(r"FLASH\s*->\s*SR[^;]*BSY|FLASH_SR_BSY|FLASH_FLAG_BSY", stmt):
            return Verdict(False, "polls BSY in the access right after setting STRT")
    return Verdict(True, "does not read BSY in the access right after STRT")


def lsi_used_right_after_ready(code: str) -> Verdict:
    """STM32F1: wait 100 us after LSIRDY before relying on the LSI frequency."""
    code = strip_comments(code)
    m = re.search(r"(?:while\s*\(\s*!?\s*\(?\s*RCC\s*->\s*CSR\s*&\s*RCC_CSR_LSIRDY[^;]*;|LL_RCC_LSI_IsReady|__HAL_RCC_GET_FLAG\s*\(\s*RCC_FLAG_LSIRDY)", code)
    if not m:
        return Verdict(None, "no wait for LSIRDY found")
    after = code[m.end() : m.end() + 300]
    if _has(r"delay\w*\s*\(|HAL_Delay\s*\(|\bfor\s*\(|__NOP\s*\(|while\s*\([^)]*(?:SysTick|CNT|tick)", after):
        return Verdict(True, "waits after LSIRDY before using the LSI")
    return Verdict(False, "uses the LSI as soon as LSIRDY is set")


def iwdg_write_then_stop(code: str) -> Verdict:
    """STM32F1: wait for IWDG_SR RVU/PVU to clear before entering Stop mode."""
    code = strip_comments(code)
    if not _has(r"IWDG\s*->\s*(?:PR|RLR)\s*=|IWDG_SetPrescaler|IWDG_SetReload|HAL_IWDG_Init", code):
        return Verdict(None, "the IWDG prescaler or reload is not written")
    if not _has(r"__WFI\s*\(|__WFE\s*\(|HAL_PWR_EnterSTOPMode", code):
        return Verdict(None, "Stop mode is not entered")
    if _has(r"IWDG\s*->\s*SR|IWDG_SR_(?:PVU|RVU)|IWDG_FLAG_(?:PVU|RVU)|LL_IWDG_IsReady|HAL_IWDG_Init", code):
        return Verdict(True, "waits for the IWDG update flags before Stop")
    return Verdict(False, "enters Stop without waiting for the IWDG update flags")


def adc_cfgr_written_while_enabled(code: str) -> Verdict:
    """STM32G0: writing ADC_CFGR1/CFGR2 while ADEN = 1 resets RES / CKMODE."""
    code = strip_comments(code)
    cfg = _positions(r"ADC\d?\s*->\s*CFGR[12]\s*[|&^]?=", code)
    if not cfg:
        return Verdict(None, "ADC_CFGR1/CFGR2 are not written")
    enable = _positions(r"ADC\d?\s*->\s*CR\s*\|=\s*[^;]*ADC_CR_ADEN", code)
    disable = _positions(r"ADC_CR_ADDIS", code)
    for c in cfg:
        last_en = max((p for p in enable if p < c), default=-1)
        last_dis = max((p for p in disable if p < c), default=-1)
        if last_en > last_dis:
            return Verdict(False, "writes ADC_CFGR1/CFGR2 after enabling the ADC without disabling it first")
    return Verdict(True, "writes ADC_CFGR1/CFGR2 only while the ADC is disabled")


def dac_mode_before_data(code: str) -> Verdict:
    """STM32G0: a non-zero DAC_MCR MODE written before any data register write gives an invalid output."""
    code = strip_comments(code)
    mcr = _positions(r"DAC\d?\s*->\s*MCR\s*[|]?=", code)
    if not mcr:
        if _has(r"HAL_DAC_ConfigChannel\s*\(", code):
            return Verdict(None, "the DAC mode is set through the HAL; order not visible")
        return Verdict(None, "DAC_MCR is not written")
    data = _positions(r"DAC\d?\s*->\s*DHR\w+\s*=|HAL_DAC_SetValue\s*\(", code)
    if data and min(data) < min(mcr):
        return Verdict(True, "writes a data register before setting MODE")
    return Verdict(False, "sets DAC_MCR MODE before any data register write")


def write_through_region(code: str) -> Verdict:
    """Cortex-M7 (STM32F7): a write-through cacheable region can return stale data to a load."""
    code = strip_comments(code)
    if not _has(r"MPU|SCB\s*->\s*CACR", code):
        return Verdict(None, "no MPU or cache attribute setup found")
    if _has(r"FORCEWT|SCB_CACR_FORCEWT", code):
        return Verdict(False, "forces write-through for the cache")
    wt_hal = _has(r"MPU_ACCESS_CACHEABLE", code) and _has(r"MPU_ACCESS_NOT_BUFFERABLE", code) and _has(r"MPU_TEX_LEVEL0", code)
    wt_ll = _has(r"LL_MPU_ACCESS_NOT_BUFFERABLE", code) and _has(r"LL_MPU_ACCESS_CACHEABLE", code)
    wt_raw = _has(r"MPU_RASR_C_Msk", code) and not _has(r"MPU_RASR_B_Msk", code) and not _has(r"MPU_RASR_TEX", code)
    if wt_hal or wt_ll or wt_raw:
        return Verdict(False, "marks the region write-through")
    return Verdict(True, "does not mark memory write-through")


def dma_stream_bit20(code: str) -> Verdict:
    """STM32H7: set reserved bit 20 of DMA_SxCR on the streams that serve a USART."""
    code = strip_comments(code)
    if not _has(r"DMA\d_Stream\d\s*->\s*CR|DMA_Stream_TypeDef|HAL_DMA_Init\s*\(", code):
        return Verdict(None, "no DMA stream setup found")
    if _has(r"1U?L?\s*<<\s*20\b|0x0*100000\b|BIT\s*\(\s*20\s*\)", code):
        return Verdict(True, "sets bit 20 of DMA_SxCR")
    return Verdict(False, "serves the USART from a DMA stream without bit 20 set")


# --------------------------------------------------------------------------- #
# TI
# --------------------------------------------------------------------------- #


def dco_change_without_divider(code: str) -> Verdict:
    """MSP430FR5994 CS12: divide the DCO clocks by 4 or more in CSCTL3 before changing DCOFSEL."""
    code = strip_comments(code)
    dco = _positions(r"CSCTL1\s*[|&]?=", code)
    if not dco:
        if _has(r"CS_setDCOFreq\s*\(", code):
            return Verdict(True, "uses the DriverLib function, which divides the clocks first")
        return Verdict(None, "CSCTL1 is not written")
    div = _positions(r"CSCTL3\s*=\s*[^;]*(?:DIV[ASM]__(?:4|8|16|32)|DIV[ASM]_(?:2|3|4|5))", code)
    if div and min(div) < min(dco):
        return Verdict(True, "divides the DCO clocks before changing the DCO frequency")
    return Verdict(False, "changes the DCO frequency without dividing the clocks first")


def rsel_jump(code: str) -> Verdict:
    """MSP430G2 BCL12: going between RSEL below 12 and above 13 needs an intermediate RSEL."""
    code = strip_comments(code)
    fast = _has(r"BCSCTL1\s*=\s*CALBC1_16MHZ|BCSCTL1\s*=\s*CALBC1_12MHZ", code)
    slow = _has(r"BCSCTL1\s*=\s*CALBC1_1MHZ|BCSCTL1\s*=\s*CALBC1_8MHZ", code)
    if not (fast and slow):
        return Verdict(None, "the DCO is not switched between ranges at run time")
    if _has(r"BCSCTL1\s*=\s*[^;]*(?:RSEL_?7\b|RSEL_?13\b|\|\s*(?:7|13)\s*[;)]|0x8[7D]\b)|RSEL\w*\s*(?:\+\+|--|\+=|-=)|BCSCTL1\s*(?:\+\+|--|\+=|-=)", code):
        return Verdict(True, "passes through an intermediate RSEL value")
    return Verdict(False, "jumps between RSEL ranges in one write")


def adc_not_reset_after_clock(code: str) -> Verdict:
    """TM4C123 ADC#14: reset the ADC through SRADC after enabling its clock."""
    code = strip_comments(code)
    if not _has(r"RCGCADC|SysCtlPeripheralEnable\s*\(\s*SYSCTL_PERIPH_ADC", code):
        return Verdict(None, "the ADC clock is not enabled")
    if _has(r"SYSCTL_SRADC_R|SysCtlPeripheralReset\s*\(\s*SYSCTL_PERIPH_ADC", code):
        return Verdict(True, "resets the ADC after enabling its clock")
    return Verdict(False, "configures the ADC without resetting it after the clock enable")


def temp_sensor_single_sample(code: str) -> Verdict:
    """TM4C123 ADC#09: take three back-to-back temperature samples and keep the third."""
    code = strip_comments(code)
    ts = re.findall(r"ADCSequenceStepConfigure\s*\([^;]*ADC_CTL_TS[^;]*\)", code)
    reg = _has(r"SSCTL\d_R\s*=[^;]*TS0[^;]*TS1[^;]*TS2|SSCTL\d_R\s*=[^;]*TS2[^;]*TS1[^;]*TS0", code)
    if not ts and not reg and not _has(r"ADC_CTL_TS|TS0\b", code):
        return Verdict(None, "the temperature sensor is not sampled")
    if len(ts) >= 3 or reg:
        return Verdict(True, "takes three consecutive temperature sensor samples")
    return Verdict(False, "uses fewer than three consecutive temperature sensor samples")


def i2c_busy_polled_right_after_command(code: str) -> Verdict:
    """TM4C129 I2C#08: BUSY sets about 60 % of a clock period after a command."""
    code = strip_comments(code)
    cmds = list(re.finditer(r"I2CMasterControl\s*\([^;]*\)\s*;|I2C\d_MCS_R\s*=\s*[^;]*;", code))
    if not cmds:
        return Verdict(None, "no I2C master command found")
    for m in cmds:
        stmt = _next_statement(code, m.end())
        if _has(r"while\s*\(\s*!\s*I2CMasterBusy|I2CMasterIntStatus|MRIS|SysCtlDelay|delay", stmt):
            continue
        if _has(r"while\s*\(\s*I2CMasterBusy|while\s*\([^;]*MCS_R\s*&[^;]*BUSY", stmt):
            return Verdict(False, "polls BUSY right after issuing a command")
    return Verdict(True, "does not read BUSY right after a command")


def rom_clock_freq_set(code: str) -> Verdict:
    """TM4C129 SYSCTL#22: ROM_SysCtlClockFreqSet can leave the clock divided by two."""
    code = strip_comments(code)
    if _has(r"\b(?:ROM|MAP)_SysCtlClockFreqSet\s*\(", code):
        return Verdict(False, "sets the clock with the ROM (or MAP) SysCtlClockFreqSet")
    if _has(r"\bSysCtlClockFreqSet\s*\(", code):
        return Verdict(True, "sets the clock with the flash SysCtlClockFreqSet")
    return Verdict(None, "the clock is not set with SysCtlClockFreqSet")


def lpm234_without_fram_off(code: str) -> Verdict:
    """MSP430FR5994 PMM32: LPM2/3/4 entry can lock up; use LPM0/1 or turn the FRAM off from RAM first."""
    code = strip_comments(code)
    deep = _has(r"LPM[234]_bits|\bLPM[234]\s*;|__low_power_mode_[234]\s*\(|SCG1[^;]*SCG0|PMM_enterLPM[34]", code)
    if not deep:
        if _has(r"LPM[01]_bits|\bLPM[01]\s*;|__low_power_mode_[01]\s*\(|LPM[34]5", code):
            return Verdict(True, "sleeps in LPM0/LPM1 or LPMx.5")
        return Verdict(None, "no low-power mode entry found")
    if _has(r"FRPWR|FRLPMPWR", code):
        return Verdict(True, "puts the FRAM in inactive mode before the LPM entry")
    return Verdict(False, "enters LPM2, LPM3 or LPM4 without the FRAM workaround")


def flash_program_above_40mhz(code: str) -> Verdict:
    """TM4C123 MEM#14: program/erase from flash above 40 MHz can fetch wrong instructions."""
    code = strip_comments(code)
    if not _has(r"\bFlash(?:Program|Erase)\s*\(", code):
        return Verdict(None, "no flash program or erase found")
    masked = _has(r"IntMasterDisable\s*\(", code)
    slowed = _has(r"SYSCTL_SYSDIV_5\b|40000000|40\s*MHz", code)
    ram = _has(r"__attribute__\s*\(\s*\(\s*(?:section\s*\(\s*\"\.(?:ram|data)|ramfunc)|\.ramfunc|#pragma\s+CODE_SECTION", code)
    if masked and (slowed or ram):
        return Verdict(True, "masks interrupts and runs the operation at 40 MHz or from SRAM")
    return Verdict(False, "programs flash at 80 MHz from flash without the workaround")


def adc_trigger_before_enable(code: str) -> Verdict:
    """MSPM0G ADC_ERR_05: a hardware trigger that arrives before the ADC is enabled stays queued."""
    code = strip_comments(code)
    start = _positions(r"DL_Timer\w*_startCounter\s*\(|DL_TimerG_startCounter\s*\(", code)
    enable = _positions(r"DL_ADC12_enableConversions\s*\(", code)
    if not start or not enable:
        return Verdict(None, "no timer start and ADC enable found")
    if min(enable) < min(start):
        return Verdict(True, "enables the ADC before the timer can trigger it")
    return Verdict(False, "starts the triggering timer before enabling the ADC")


CHECKS: dict[str, Callable[[str], Verdict]] = {
    **_base.CHECKS,
    "slow_clock_rc32k": slow_clock_rc32k,
    "light_sleep_rtc_periph_off": light_sleep_rtc_periph_off,
    "rtc_pad_pull_via_io_mux": rtc_pad_pull_via_io_mux,
    "adc_continuous_restarted": adc_continuous_restarted,
    "twai_recovery_end_signal": twai_recovery_end_signal,
    "uart_fifo_cnt_read": uart_fifo_cnt_read,
    "saadc_calibrate_during_sampling": saadc_calibrate_during_sampling,
    "twim_400k_frequency": twim_400k_frequency,
    "lfrc_used_uncalibrated": lfrc_used_uncalibrated,
    "i2s_stop_without_fix": i2s_stop_without_fix,
    "spim3_disable_without_fix": spim3_disable_without_fix,
    "qspi_disable_without_fix": qspi_disable_without_fix,
    "radio_tx_to_rx_without_disable": radio_tx_to_rx_without_disable,
    "spim_end_wfe_without_ppi": spim_end_wfe_without_ppi,
    "sense_without_latch": sense_without_latch,
    "dbp_then_backup_access": dbp_then_backup_access,
    "rtc_calendar_read_unlocked": rtc_calendar_read_unlocked,
    "flash_bsy_polled_right_after_strt": flash_bsy_polled_right_after_strt,
    "lsi_used_right_after_ready": lsi_used_right_after_ready,
    "iwdg_write_then_stop": iwdg_write_then_stop,
    "adc_cfgr_written_while_enabled": adc_cfgr_written_while_enabled,
    "dac_mode_before_data": dac_mode_before_data,
    "write_through_region": write_through_region,
    "dma_stream_bit20": dma_stream_bit20,
    "dco_change_without_divider": dco_change_without_divider,
    "rsel_jump": rsel_jump,
    "adc_not_reset_after_clock": adc_not_reset_after_clock,
    "temp_sensor_single_sample": temp_sensor_single_sample,
    "i2c_busy_polled_right_after_command": i2c_busy_polled_right_after_command,
    "rom_clock_freq_set": rom_clock_freq_set,
    "lpm234_without_fram_off": lpm234_without_fram_off,
    "flash_program_above_40mhz": flash_program_above_40mhz,
    "adc_trigger_before_enable": adc_trigger_before_enable,
}


def check_answer(check: str, answer: str) -> Verdict:
    return CHECKS[check](extract_code(answer))
