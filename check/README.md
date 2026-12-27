# GitHub Action: errata check

Lists, on every push or pull request, the silicon errata your firmware should
check: the action reads the project files with `check_project` (STM32CubeMX
`.ioc`, `platformio.ini`, ESP-IDF `sdkconfig`, Zephyr `prj.conf` and board
overlays), finds the chip and the peripherals the project turns on, and
writes a table of their errata to the job summary. On a pull request it also
writes the high-impact errata (hardware damage, security, data corruption,
hang or reset) as one comment, updated on every run. By default it only
warns; `fail-on` makes it fail.

```yaml
# .github/workflows/errata.yml in your firmware repository
name: Errata
on: [push, pull_request]
permissions:
  contents: read
  pull-requests: write   # for the comment; leave it out with comment: false
jobs:
  errata:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: BLogic-Microelectronic/mcu-errata-mcp/check@main
        with:
          path: firmware            # project folder; default: the repository root
          fail-on: data_corruption  # default never: only warn
          comment: true             # default true: comment on pull requests
```

| `fail-on` | The step fails when |
| --- | --- |
| `never` (default) | never; high-impact errata are shown as warnings |
| `errata` | any erratum is listed |
| an impact level | any listed erratum has that impact or a more severe one, in this order: `hardware_damage`, `security`, `data_corruption`, `hang_or_reset`, `functional`, `performance`, `cosmetic` |

An erratum's impact is set only where its source document states it, so an
erratum with no stated impact counts only for `errata`. Pull requests from
forks get a read-only token: the comment is then skipped with a warning and
the table stays in the job summary.

The action installs the server from its own copy of this repository with
`uv` and runs `mcu-errata-mcp-check`. It only reads the project folder and
needs no token. The same command runs locally:

```sh
# --format: text (default), markdown, or github (annotations and job summary)
# --fail-on: never (default), errata, or an impact level (exit code 1 when one is listed)
# --comment FILE: also write the pull request comment (high-impact errata) to FILE
uvx --from git+https://github.com/BLogic-Microelectronic/mcu-errata-mcp mcu-errata-mcp-check path/to/project
```
