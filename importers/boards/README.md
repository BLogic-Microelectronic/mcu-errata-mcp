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

Zephyr boards are read from its `st`, `nordic`, `nxp` and `ti` folders. A
Zephyr board with several SoCs is written once per SoC as `board/soc`, the
qualifier Zephyr's `BOARD` takes, with the `select` line guarded by that SoC.

## Which boards are kept

A board is written only when its chip name resolves to exactly one chip group
in the data, after the spelling changes listed in the script's docstring
(upper case, `nRF`, a `TI_` prefix or a Nordic core suffix dropped, an STM32
`XX` wildcard dropped), and when that chip is one of the P1 chips:

- STM32F1, F3, F4, F7, H7, L0, L4 and WB55;
- nRF52832 and nRF52840;
- i.MX RT1061/1062, Kinetis K64F, LPC176x and MCX N947;
- MSP430G2553, MSP430FR2355, MSP430FR5994, MSP430F5529, TM4C123x and TM4C129x.

No board is added by hand. Boards whose chip has no data here are left out,
for example the Nucleo-F439ZI (no STM32F439 data), the MIMXRT1064-EVK (the
RT1060 errata sheets name the 1061 and 1062 only) and the FRDM-MCXN947
(Zephyr names `MCXN947VDF`, while the errata sheet lists `MCXN947VDFT`).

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
    --platformio /tmp/pio/platform-freescalekinetis v11.1.0 > data/boards.yaml
uv run mcu-errata-mcp-validate data
```

The validator checks the file against `schema/boards.schema.json`, rejects a
link to a branch, a board listed twice for one build system, and a board
whose chip does not resolve to one chip group.
