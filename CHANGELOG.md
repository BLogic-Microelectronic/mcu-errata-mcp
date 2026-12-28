# Changelog

Changes to the server, its tools and the bundled data, newest first. The
package has no release yet; everything below is on `main`. Each entry names
the pull request with the details.

## Unreleased

### Tools

- Peripheral names with an instance number, port or pin (`I2C1`, `USART2`,
  `HRTIM1`, `GPIOA`, `PA8`) are read as their block, and vendor names
  (`uarte`, `gpdma`, `lpi2c`, `flexcan`, `ctimer`, `ta`, `tb`, `ssi`, `timg`,
  `tima`, `pmm`, `ucs`, `usci`, `eusci`) are understood; MSP430's `UCAx` is
  read as usart and spi, `UCBx` as spi and i2c. A name that is not
  understood gets `peripheral_recognized: false`, never "no errata" (#475).
- A series name whose parts with data are all in one chip group (`RP2350`,
  `STM32WB55`, `MCXN947`) resolves to that group, with a note naming the
  parts it covers (#477).
- `check_project` and the `check` Action count errata tagged with a
  peripheral, as `check_before_coding` does (#476), and read PlatformIO
  `extends`, `${section.option}` and inline comments, nRF Connect SDK sysbuild
  builds and `CONFIG_ESP_REV_MIN_FULL` below 100; `managed_components` is
  skipped and the file limit is reported (#478).
- The `check` Action's pull request comment counts errata whose impact the
  source does not state, instead of calling them not high-impact (#474).
- `get_revision_check` gives C code for ESP32-C2 and ESP32-P4, takes the
  ESP32-C3 and ESP32-S2 eFuse addresses from ESP-IDF and handles the ESP32-S3
  v0.0 case (#470 to #473).

### Data

- 703 ST records have `impact` from their own errata sheet: 586
  `data_corruption` and 117 `hang_or_reset` (#474, #483). A review of all
  the records first set removed 21 where the word was the trigger rather
  than the effect, and changed 10 to `hang_or_reset` (#483).
- `data/boards.yaml` lists every PlatformIO board of the platforms read whose
  chip has data: 704 PlatformIO boards, from 121 (#479).

### Package

- `.github/workflows/publish.yml` uploads the package to PyPI when a release
  is published: `uv build`, then trusted publishing from the `pypi`
  environment, with no token. It stops if the release tag is not the version
  in `pyproject.toml` (#487).
- The package's long description, the README that PyPI shows, has its
  relative links and the banner image as GitHub addresses at the release tag,
  since PyPI has none of the repository's other files (#486).
- `pyproject.toml` has `[project.urls]` and the licence expression
  `Apache-2.0 AND CC-BY-4.0 AND CC-BY-SA-4.0`, since the package ships the
  CC-licensed data.
