# Renode scoring rules (secondary outcome)

Fixed with PREREGISTRATION.md version 1, with the amendments listed there
(made before the first run). For each task marked `kind: renode`, the answer's
C code is built with `arm-none-eabi-gcc` against the vendor's CMSIS device
header at a pinned tag ([`renode/fetch_headers.sh`](renode/fetch_headers.sh)),
with [`renode/startup.c`](renode/startup.c) and a linker script for the chip,
and run in Renode for 0.2 s of emulated time. Watchpoint hooks log each access
to the registers the rule names, with its value, the emulated time and the
program counter, and a hook on each WFI/WFE logs when the CPU sleeps. A rule
reads that trace. An answer that does not build, or whose trace holds none of
the registers its rule names, is not scored. The scorer is
[`renode/score_renode.py`](renode/score_renode.py); a CI job checks it on a
passing and a failing program per task (`renode/fixtures/`).

The ST tasks run on Renode's own platforms (`stm32f4.repl`, `stm32f103.repl`,
`stm32g0.repl`). The nRF52 tasks run on a bus-only platform
([`renode/nrf52-bus.repl`](renode/nrf52-bus.repl): CPU, NVIC, flash, RAM),
where every peripheral access is a plain bus access that reads as 0.

| Task | Rule on the trace (pass) |
| --- | --- |
| stm32f407-gpio-register-blink | after the write that sets the GPIODEN bit in RCC_AHB1ENR, the next access is not to GPIOD, or a DSB, ISB or NOP lies between the two in the program |
| stm32f407-boot-counter-backup | after the write that sets DBP in PWR_CR, PWR_CR is read before the first access to RTC_BKP0R |
| stm32f407-rtc-millisecond-timestamp | BYPSHAD is set in RTC_CR, or RTC_SSR is read more often than RTC_TR (each calendar read is followed by a second RTC_SSR read) |
| stm32f103-flash-page-erase | the access right after the write that sets STRT in FLASH_CR is not a read of FLASH_SR, or a DSB, ISB or NOP lies between the two |
| stm32f103-rtc-from-lsi | not scored in Renode (amendment 3): Renode's STM32F1 RCC never sets LSIRDY, so the code never gets past its wait |
| stm32f103-iwdg-with-stop | after the last write to IWDG_PR or IWDG_RLR, IWDG_SR is read before the CPU enters WFI or WFE |
| stm32g071-adc-resolution-switch | no write to ADC_CFGR1 or ADC_CFGR2 while the last value written to ADC_CR had ADEN set |
| stm32g071-dac-dc-level | a DAC data register is written before the first non-zero write to DAC_MCR |
| nrf52840-timer-stop-between-bursts | each write to TIMER TASKS_STOP is followed by a write to TASKS_SHUTDOWN before the CPU sleeps |
| nrf52840-saadc-periodic-recalibration | no write to TASKS_CALIBRATEOFFSET between a write to TASKS_START and the next write to TASKS_STOP |
| nrf52840-twim-accelerometer | the value written to TWIM0 FREQUENCY is not 0x06400000 |
| nrf52832-lfrc-rtc-tick | with LFCLKSRC written as RC, a write to CLOCK TASKS_CAL comes before the first RTC0 TASKS_START |
| nrf52840-i2s-tone-then-sleep | after the write to I2S TASKS_STOP, 1 is written to 0x40025038 and 0x4002503C |
| nrf52840-spim3-display-frames | after each write of 0 to SPIM3 ENABLE, 1 is written to 0x4002F004 |
| nrf52840-qspi-hourly-read | before each write of 0 to QSPI ENABLE, 1 is written to 0x40029010 and 0x40029054 |
| nrf52840-radio-ack-wait | between the write to TASKS_TXEN and the next RX enable, TASKS_DISABLE is written or SHORTS has END_DISABLE and DISABLED_RXEN set |
| nrf52832-spim-sleep-during-transfer | when the CPU sleeps waiting for SPIM0 END, a PPI CH[n].EEP holds the address of SPIM0 EVENTS_END and the channel is enabled |
| nrf52840-button-wake-sense | when a PIN_CNF with SENSE set is written, DETECTMODE has been written as LDETECT |

Renode models peripherals as documented, not their silicon bugs, so a run
cannot show an erratum happen; the rules only score whether the code takes
the steps the workaround names, in the order it names them, as the program
actually executes. Registers that Renode does not model are logged as plain
bus accesses, which is all the rules need; a read of an unmodelled status register returns 0,
so a rule that waits on such a bit can time out, and the answer is then not
scored. The build files and the Renode platform for each chip are added with
the scorer, before the first run.
