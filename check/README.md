# GitHub Action: errata check

Lists, on every push or pull request, the silicon errata your firmware should
check: the action reads the project files with `check_project` (STM32CubeMX
`.ioc`, `platformio.ini`, ESP-IDF `sdkconfig`, Zephyr `prj.conf`), finds the
chip and the peripherals the project turns on, and writes a table of their
errata to the job summary, with one notice per project file.

```yaml
# .github/workflows/errata.yml in your firmware repository
name: Errata
on: [push, pull_request]
jobs:
  errata:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: BLogic-Microelectronic/mcu-errata-mcp/check@v1
        with:
          path: firmware        # project folder; default: the repository root
          fail-on: never        # or "errata": fail when any erratum is listed
```

The action installs the server from its own copy of this repository with
`uv` and runs `mcu-errata-mcp-check`. It only reads the project folder and
needs no token. The same command runs locally:

```sh
# --format: text (default), markdown, or github (annotations and job summary)
# --fail-on: never (default) or errata (exit code 1 when any erratum is listed)
uvx --from git+https://github.com/BLogic-Microelectronic/mcu-errata-mcp mcu-errata-mcp-check path/to/project
```
