"""Write data/boards.yaml from Zephyr and PlatformIO board definitions.

Each board's chip is read from its own definition file:

- Zephyr (``boards/<vendor>/<board>/``): the ``SOC_PART_NUMBER_*`` that
  ``Kconfig.<board>`` selects, else its first ``SOC_*``, else the first SoC
  in ``board.yml``.
- PlatformIO (``platform-*/boards/<board>.json``): ``build.mcu``, else the
  stem of ``debug.svd_path`` (the Tiva C boards give ``lptm4c123gh6pm`` as
  ``build.mcu`` and ``TM4C123GH6PM.svd`` as the SVD file).

A name is kept only when ``resolve_chip`` maps it to exactly one chip group
in the data, after these spelling changes and nothing else: upper case;
``nRF`` for ``NRF``; a ``TI_`` prefix dropped (Zephyr's Kconfig symbols);
the ``_CPUAPP``-style core suffix of a Nordic SoC dropped; for STM32 a
trailing ``XX``-style wildcard (``STM32F401XE``) dropped; NXP's ``M`` put in
front of ``IMXRT`` (``imxrt1062`` is the MIMXRT1062). Only boards of the
kinds in ``KINDS`` (the P1 boards of the target list) are written for
Zephyr; every PlatformIO board whose definition names such a chip is written.

Usage (each checkout at the tag given with it)::

    uv run python importers/boards/build_boards.py \
        --zephyr /path/to/zephyr v4.5.1 \
        --platformio /path/to/platform-ststm32 v20.1.0 \
        --platformio /path/to/platform-nordicnrf52 v11.1.0 ... > data/boards.yaml
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.core.errors import McuErrataMcpError
from mcu_errata_mcp.core.resolve import resolve_chip

ZEPHYR_VENDORS = ("st", "nordic", "nxp", "ti", "espressif", "raspberrypi")

# The P1 boards of the target list, by kind: a board is written when its id
# or its full name matches one of these.
KINDS = {
    "Nucleo": re.compile(r"^nucleo", re.I),
    "Discovery": re.compile(r"disco", re.I),
    "Raspberry Pi Pico and Pico 2": re.compile(r"^(rpi_)?pico2?$", re.I),
    "ESP32 DevKit": re.compile(r"devkit|^esp32dev$", re.I),
    "nRF DK": re.compile(r"^nrf[0-9a-z]*_?dk(/|$)", re.I),
    "TI LaunchPad": re.compile(r"launch|^lp_|^lpmsp430|^lptm4c|^lplm4f", re.I),
    "Teensy 4.x": re.compile(r"^teensy4", re.I),
    "FRDM": re.compile(r"^frdm", re.I),
}

def _spellings(name: str) -> list[str]:
    u = name.upper()
    out = [u]
    if u.startswith("TI_"):
        out.append(u[3:])
    m = re.match(r"^(NRF[0-9]+[A-Z]?)_[A-Z0-9_]+$", u)
    if m:
        out.append(m.group(1))
    m = re.match(r"^(STM32[A-Z0-9]+?)X[A-Z0-9]*$", u)
    if m:
        out.append(m.group(1))
    if u.startswith("IMXRT"):
        out.append("M" + u)
    return ["nRF" + s[3:] if s.startswith("NRF") else s for s in out]


def _line(lines: list[str], pattern: str) -> int | None:
    for i, line in enumerate(lines, 1):
        if re.search(pattern, line):
            return i
    return None


def zephyr_boards(root: Path, tag: str):
    """(ecosystem, id, full name, [(chip name, url)]) per board and SoC.

    A board with one SoC is listed by its name; a board with several
    (``nrf52dk``: nRF52805, nRF52810, nRF52832) once per SoC as
    ``board/soc``, the qualifier Zephyr's BOARD takes, since the name alone
    does not say which chip is meant.
    """
    base = f"https://github.com/zephyrproject-rtos/zephyr/blob/{tag}/"
    for vendor in ZEPHYR_VENDORS:
        for by in sorted((root / "boards" / vendor).glob("*/board.yml")):
            doc = yaml.safe_load(by.read_text(encoding="utf-8"))
            yml_lines = by.read_text(encoding="utf-8").splitlines()
            for b in doc.get("boards") or [doc["board"]]:
                socs = [s["name"] for s in b.get("socs", [])]
                kc = by.parent / f"Kconfig.{b['name']}"
                kc_lines = kc.read_text(encoding="utf-8").splitlines() if kc.exists() else []
                kc_rel = kc.relative_to(root).as_posix() if kc.exists() else ""
                for soc in socs:
                    cond = f"BOARD_{b['name']}_{soc}".upper()
                    names: list[tuple[str, str]] = []
                    for kind in ("PART_NUMBER_", ""):
                        for i, line in enumerate(kc_lines, 1):
                            m = re.match(r"\s*select\s+SOC_(\w+)(?:\s+if\s+(.+))?$", line.strip())
                            if not m:
                                continue
                            sym, guard = m.group(1), m.group(2)
                            if kind and not sym.startswith(kind):
                                continue
                            if not kind and sym.startswith("PART_NUMBER_"):
                                continue
                            if guard and (len(socs) == 1 or cond not in re.findall(r"\w+", guard)):
                                continue
                            if not guard and len(socs) > 1:
                                continue
                            names.append((sym[len(kind):], f"{base}{kc_rel}#L{i}"))
                    i = _line(yml_lines, r"-\s*name:\s*['\"]?" + re.escape(soc) + r"['\"]?\s*(#.*)?$")
                    if i:
                        names.append((soc, f"{base}{by.relative_to(root).as_posix()}#L{i}"))
                    board_id = b["name"] if len(socs) == 1 else f"{b['name']}/{soc}"
                    yield "zephyr", board_id, b.get("full_name"), names, vendor


def platformio_boards(root: Path, tag: str):
    base = f"https://github.com/platformio/{root.name}/blob/{tag}/"
    MCU_KEY, SVD_KEY = r"\"mcu\"", r"\"svd_path\""  # no backslash inside an f-string before 3.12
    for bj in sorted((root / "boards").glob("*.json")):
        text = bj.read_text(encoding="utf-8")
        doc = json.loads(text)
        lines = text.splitlines()
        rel = bj.relative_to(root).as_posix()
        names = []
        mcu = (doc.get("build", {}).get("mcu") or "").strip()  # some definitions end in a space
        if mcu:
            names.append((mcu, f"{base}{rel}#L{_line(lines, MCU_KEY)}"))
        svd = doc.get("debug", {}).get("svd_path")
        if svd:
            names.append((Path(svd).stem, f"{base}{rel}#L{_line(lines, SVD_KEY)}"))
        yield "platformio", bj.stem, doc.get("name"), names, doc.get("vendor")


# Kinds that are one maker's own boards: the definition must name that maker
# (Zephyr's vendor folder, PlatformIO's "vendor").
MAKERS = {"ESP32 DevKit": ("espressif",), "Raspberry Pi Pico and Pico 2": ("raspberrypi", "raspberry pi")}


def _kind(board: str, full_name: str | None, maker: str | None) -> str | None:
    for kind, pattern in KINDS.items():
        if not (pattern.search(board) or (full_name and pattern.search(full_name))):
            continue
        if kind in MAKERS and (maker or "").lower() not in MAKERS[kind]:
            continue
        return kind
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--zephyr", nargs=2, metavar=("DIR", "TAG"), required=True)
    ap.add_argument("--platformio", nargs=2, metavar=("DIR", "TAG"), action="append", default=[])
    args = ap.parse_args(argv)
    ds = load_dataset(with_boards=False)
    sources = [zephyr_boards(Path(args.zephyr[0]), args.zephyr[1])]
    sources += [platformio_boards(Path(d), t) for d, t in args.platformio]
    entries = []
    for source in sources:
        for ecosystem, board, full_name, names, maker in source:
            for name, url in names:
                found = None
                for spelling in _spellings(name):
                    try:
                        found = (resolve_chip(ds, spelling), spelling)
                        break
                    except McuErrataMcpError:
                        continue
                if found:
                    break
            # Zephyr: the P1 kinds only. PlatformIO: every board of the platforms
            # read whose own definition names a chip with data here.
            if found and (ecosystem == "platformio" or _kind(board, full_name, maker)):
                entries.append((ecosystem, board, full_name, found[1], url))
    entries.sort(key=lambda e: (e[0], e[1].lower()))
    out = [
        "# Development boards and the chip on each, as their Zephyr and PlatformIO",
        "# board definitions name it at the release in each source_url: every",
        "# PlatformIO board of the platforms read whose chip has data here, and the",
        "# Zephyr boards of the P1 kinds (Nucleo, Discovery, Pico, ESP32 DevKit,",
        "# nRF DK, TI LaunchPad, Teensy 4.x, FRDM). Written by",
        "# importers/boards/build_boards.py: do not edit by hand, run it again.",
        "kind: boards",
        'schema_version: "1"',
        "boards:",
    ]
    for ecosystem, board, full_name, chip, url in entries:
        out.append(f"  - id: {json.dumps(board)}")
        out.append(f"    ecosystem: {ecosystem}")
        if full_name:
            out.append(f"    name: {json.dumps(full_name, ensure_ascii=False)}")
        out.append(f"    chip: {json.dumps(chip)}")
        out.append(f"    source_url: {json.dumps(url)}")
    sys.stdout.write("\n".join(out) + "\n")
    print(f"{len(entries)} boards", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
