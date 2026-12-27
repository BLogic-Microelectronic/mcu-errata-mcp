# Development boards (`data/boards.yaml`)

`build_boards.py` writes `data/boards.yaml`, the list that lets a board name
(`nucleo_f401re`, `nrf52840dk/nrf52840`, `lpmsp430g2553`) stand for its chip
in `resolve_chip` and in `check_project`.

## Where each chip comes from

Every chip is read from the board's own definition, at a release tag, and
the entry links to that line:

| Source | Tag | File and field |
| --- | --- | --- |
| [Zephyr](https://github.com/zephyrproject-rtos/zephyr) | v4.5.1 | `boards/<vendor>/<board>/Kconfig.<board>`: the `SOC_PART_NUMBER_*` it selects, else its `SOC_*`; else the SoC in `board.yml` |
| [platform-ststm32](https://github.com/platformio/platform-ststm32) | v20.1.0 | `boards/<board>.json`: `build.mcu` |
| [platform-nordicnrf52](https://github.com/platformio/platform-nordicnrf52) | v11.1.0 | same |
| [platform-timsp430](https://github.com/platformio/platform-timsp430) | v2.4.0 | same |
| [platform-titiva](https://github.com/platformio/platform-titiva) | v3.1.0 | `debug.svd_path` (its `build.mcu` carries an `lp` prefix) |
| [platform-nxpimxrt](https://github.com/platformio/platform-nxpimxrt) | v7.7.0 | `build.mcu` |
| [platform-nxplpc](https://github.com/platformio/platform-nxplpc) | v11.1.0 | same |
| [platform-freescalekinetis](https://github.com/platformio/platform-freescalekinetis) | v11.1.0 | same |
| [platform-espressif32](https://github.com/platformio/platform-espressif32) | v9.0.0 | same |
| [platform-raspberrypi](https://github.com/platformio/platform-raspberrypi) | v1.20.0 | same |
| [platform-teensy](https://github.com/platformio/platform-teensy) | v6.1.0 | same |

Zephyr boards are read from its `st`, `nordic`, `nxp`, `ti`, `espressif` and
`raspberrypi` folders. A Zephyr board with several SoCs is written once per
SoC as `board/soc`, the qualifier Zephyr's `BOARD` takes, with the `select`
line guarded by that SoC.

## Which boards are kept

PlatformIO: every board of the platforms above whose definition names a chip
with data here, whoever makes the board (Blue Pill, Black Pill, Seeed XIAO,
Arduino Nano 33 BLE, the many third-party ESP32 boards). Zephyr: the P1 boards
of the target list, by kind (`KINDS` in the script, matched on the board's id
or full name): Nucleo, Discovery, Raspberry Pi Pico and Pico 2, ESP32 DevKit,
nRF DK, TI LaunchPad, Teensy 4.x and FRDM; the DevKits must be Espressif's own
and the Picos Raspberry Pi's (the definition's vendor). A board is written
only when its chip name resolves to exactly one chip group in the data, after
the spelling changes listed in the script's docstring.

No board is added by hand, and boards whose chip has no data here are left
out (for example the Nucleo-F439ZI: there is no STM32F439 data). The plan
asks for each board's official page too; the entries link to the definition
line instead, the one source that names the chip.

## Running it

```sh
# Clone each source at its tag; --depth 1 keeps only that commit.
git clone --depth 1 --branch v4.5.1 https://github.com/zephyrproject-rtos/zephyr /tmp/zephyr
git clone --depth 1 --branch v20.1.0 https://github.com/platformio/platform-ststm32 /tmp/pio/platform-ststm32
# ... the other platforms at the tags above ...

# --zephyr DIR TAG and each --platformio DIR TAG: a checkout and the tag its links use.
uv run python importers/boards/build_boards.py \
    --zephyr /tmp/zephyr v4.5.1 \
    --platformio /tmp/pio/platform-ststm32 v20.1.0 \
    --platformio /tmp/pio/platform-nordicnrf52 v11.1.0 \
    --platformio /tmp/pio/platform-timsp430 v2.4.0 \
    --platformio /tmp/pio/platform-titiva v3.1.0 \
    --platformio /tmp/pio/platform-nxpimxrt v7.7.0 \
    --platformio /tmp/pio/platform-nxplpc v11.1.0 \
    --platformio /tmp/pio/platform-freescalekinetis v11.1.0 \
    --platformio /tmp/pio/platform-espressif32 v9.0.0 \
    --platformio /tmp/pio/platform-raspberrypi v1.20.0 \
    --platformio /tmp/pio/platform-teensy v6.1.0 > data/boards.yaml
uv run mcu-errata-mcp-validate data
```

The validator checks the file against `schema/boards.schema.json`, rejects a
link to a branch, a board listed twice for one build system, and a board
whose chip does not resolve to one chip group.
