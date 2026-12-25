"""check_project: read a firmware project's own files and say which errata to check.

The reader looks for four kinds of project file and takes from each the chip
and the peripherals the project turns on:

- STM32CubeMX ``*.ioc``: ``Mcu.UserName`` (or ``Mcu.Name``) and the ``Mcu.IPn``
  lines, one per enabled peripheral instance (``I2C1``, ``USART2``, ...).
- PlatformIO ``platformio.ini``: ``board_build.mcu`` of each ``[env:...]``, or
  the chip of its ``board`` from the board list (``data/boards.yaml``).
- ESP-IDF ``sdkconfig`` (or ``sdkconfig.defaults``): ``CONFIG_IDF_TARGET`` and a
  few options that turn on a block (``CONFIG_BT_ENABLED``, ``CONFIG_SPIRAM``, ...).
- Zephyr / nRF Connect SDK: ``prj.conf`` for the drivers (``CONFIG_I2C=y``, ...),
  and the chip from ``build/zephyr/.config`` (``CONFIG_SOC``) when the project
  has been built, otherwise from the board that ``CMakeLists.txt`` sets, through
  the board list.

Reading is bounded and read-only: the given folder only, no symbolic links
followed or read (a link given as the path is refused), files over
``MAX_FILE_BYTES`` skipped, at most ``MAX_ENTRIES`` directory entries walked and
``MAX_DEPTH`` levels deep. Nothing is written or executed.
"""

from __future__ import annotations

import configparser
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcu_errata_mcp.core import ErrataDataset
from mcu_errata_mcp.core.errors import McuErrataMcpError
from mcu_errata_mcp.core.resolve import record_applies_to_part, resolve_chip
from mcu_errata_mcp.core.vocabulary import canonical_peripheral

MAX_FILE_BYTES = 1_000_000
MAX_ENTRIES = 20_000
MAX_DEPTH = 6
MAX_TARGETS = 20
# Folders that hold dependencies, caches or tool state, not the project's own files.
SKIP_DIRS = {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__", ".pio", ".cache"}

FORMATS = ("stm32cubemx", "platformio", "esp-idf", "zephyr")

# ESP-IDF options that mean a block is in use. Only options whose meaning is
# plain from their name; peripheral drivers such as I2C or SPI have no option.
SDKCONFIG_PERIPHERALS = {
    "CONFIG_BT_ENABLED": ("bluetooth",),
    "CONFIG_SPIRAM": ("psram",),
    "CONFIG_ULP_COPROC_ENABLED": ("ulp",),
    "CONFIG_ETH_USE_ESP32_EMAC": ("ethernet",),
}

# Zephyr driver options and the block each one drives. Nordic files its
# Bluetooth errata under "radio", so CONFIG_BT asks for both names.
ZEPHYR_PERIPHERALS = {
    "CONFIG_ADC": ("adc",),
    "CONFIG_BT": ("bluetooth", "radio"),
    "CONFIG_CAN": ("can",),
    "CONFIG_COUNTER": ("timer",),
    "CONFIG_ENTROPY_GENERATOR": ("rng",),
    "CONFIG_FLASH": ("flash",),
    "CONFIG_GPIO": ("gpio",),
    "CONFIG_I2C": ("i2c",),
    "CONFIG_I2S": ("i2s",),
    "CONFIG_NFC_T2T_NRFXLIB": ("nfc",),
    "CONFIG_NFC_T4T_NRFXLIB": ("nfc",),
    "CONFIG_PWM": ("pwm",),
    "CONFIG_RTC": ("rtc",),
    "CONFIG_SERIAL": ("usart",),
    "CONFIG_SPI": ("spi",),
    "CONFIG_USB_DEVICE_STACK": ("usbd",),
    "CONFIG_USB_DEVICE_STACK_NEXT": ("usbd",),
    "CONFIG_WATCHDOG": ("watchdog",),
}

UNSUPPORTED_NOTE = (
    "No project file this tool reads was found: STM32CubeMX .ioc, platformio.ini, "
    "ESP-IDF sdkconfig, or Zephyr prj.conf. Pass the part number to check_before_coding instead."
)
NEXT_STEP_NOTE = (
    "errata counts the errata per peripheral. Before changing code for a peripheral, "
    "call check_before_coding(chip, peripheral) for the workarounds."
)


class ProjectPathError(McuErrataMcpError):
    """The path cannot be read as a project folder."""


@dataclass
class Target:
    """One chip a project file names, with the peripherals it turns on."""

    file: str
    format: str
    chip_name: str | None
    peripherals: list[str] = field(default_factory=list)
    not_mapped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    board: tuple[str, str] | None = None  # (board name, build system) when only a board is named


def check_project(dataset: ErrataDataset, path: str) -> dict[str, Any]:
    """The answer of the check_project tool for ``path``."""
    root = _project_root(path)
    files = list(_project_files(root))
    targets: list[Target] = []
    for rel, kind in files:
        targets.extend(_READERS[kind](root, rel))
    if not targets:
        return {"path": path, "status": "unsupported", "targets": [], "notes": [UNSUPPORTED_NOTE]}
    notes = [NEXT_STEP_NOTE]
    if len(targets) > MAX_TARGETS:
        notes.append(f"{len(targets)} targets found; the first {MAX_TARGETS} are shown.")
        targets = targets[:MAX_TARGETS]
    return {
        "path": path,
        "status": "ok",
        "targets": [_answer(dataset, t) for t in targets],
        "notes": notes,
    }


def _answer(dataset: ErrataDataset, t: Target) -> dict[str, Any]:
    out: dict[str, Any] = {"file": t.file, "format": t.format, "chip_name": t.chip_name, "chip": None}
    notes = list(t.notes)
    info = None
    if t.chip_name is None and t.board is not None:
        name, ecosystem = t.board
        found = dataset.boards_named(name, ecosystem)
        label = "PlatformIO" if ecosystem == "platformio" else "Zephyr"
        if found:
            t.chip_name = found[0].chip
            out["chip_name"] = t.chip_name
            out["board"] = name
            notes.append(f"Chip read from {label} board {name!r}: {found[0].source_url}")
        else:
            notes.append(
                f"{label} board {name!r} is not in the board list (boards.yaml): pass the board's "
                "part number to check_before_coding."
            )
    if t.chip_name:
        # Zephyr names the core in CONFIG_SOC for multi-core parts ("nrf5340_cpuapp").
        for name in dict.fromkeys((t.chip_name, t.chip_name.split("_")[0])):
            try:
                info = resolve_chip(dataset, name)
                break
            except McuErrataMcpError as exc:
                error = exc
        if info is None:
            notes.append(f"{t.chip_name}: {error}")
    if info is not None:
        out["chip"] = {"vendor": info.vendor, "family": info.family, "part_numbers": list(info.part_numbers)}
    counts: dict[str, int] = {}
    if info is not None:
        for p in sorted(set(t.peripherals)):
            n = sum(
                1
                for r in dataset.records_for_chip(info, peripheral=p)
                if record_applies_to_part(r, t.chip_name or "", info)
            )
            if n:
                counts[p] = n
    out["peripherals"] = sorted(set(t.peripherals))
    out["errata"] = counts
    if t.not_mapped:
        out["not_mapped"] = sorted(set(t.not_mapped))
    if notes:
        out["notes"] = notes
    return out


def _project_root(path: str) -> Path:
    if not isinstance(path, str) or not path.strip():
        raise ProjectPathError("path is required: the project folder to read")
    given = Path(path.strip()).expanduser()
    if given.is_symlink():
        raise ProjectPathError(f"{path} is a symbolic link; pass the folder itself")
    if not given.is_dir():
        raise ProjectPathError(f"{path} is not a folder")
    return given.resolve()


def _project_files(root: Path) -> Iterable[tuple[str, str]]:
    """(path relative to root, format) for each project file found, in a stable order."""
    seen = 0
    found: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        depth = len(here.relative_to(root).parts)
        seen += len(dirnames) + len(filenames)
        if seen > MAX_ENTRIES:
            break
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_DIRS and depth < MAX_DEPTH and not (here / d).is_symlink()
        )
        for name in sorted(filenames):
            kind = _kind(here, name)
            if kind is None:
                continue
            full = here / name
            if full.is_symlink() or not full.is_file():
                continue
            if full.stat().st_size > MAX_FILE_BYTES:
                continue
            found.append((full.relative_to(root).as_posix(), kind))
    return found


def _kind(here: Path, name: str) -> str | None:
    if name.endswith(".ioc"):
        return "stm32cubemx"
    if name == "platformio.ini":
        return "platformio"
    if name in ("sdkconfig", "sdkconfig.defaults"):
        return "esp-idf"
    if name == "prj.conf":
        return "zephyr"
    return None


def _safe_file(root: Path, file: Path) -> Path | None:
    """``file`` if it is a regular file under ``root`` reached through no symbolic
    link and not over the size limit, else None."""
    try:
        rel = file.relative_to(root)
    except ValueError:
        return None
    here = root
    for part in rel.parts:
        here = here / part
        if here.is_symlink():
            return None
    if not here.is_file() or here.stat().st_size > MAX_FILE_BYTES:
        return None
    return here


def _read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8", errors="replace")


def _key_values(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"')
    return out


# --- STM32CubeMX -------------------------------------------------------------

_IOC_IP = re.compile(r"^Mcu\.IP\d+$")
# CubeMX entries that are configuration screens, not peripheral blocks.
_IOC_NOT_BLOCKS = {"SYS", "NVIC", "CORTEX_M0", "CORTEX_M0+", "CORTEX_M3", "CORTEX_M4", "CORTEX_M7", "CORTEX_M33"}


def _read_ioc(root: Path, rel: str) -> list[Target]:
    kv = _key_values(_read(root, rel))
    chip = kv.get("Mcu.UserName") or kv.get("Mcu.Name") or None
    t = Target(rel, "stm32cubemx", chip)
    for key, value in kv.items():
        if _IOC_IP.match(key) and value not in _IOC_NOT_BLOCKS:
            name = _ioc_peripheral(value)
            if name:
                t.peripherals.append(name)
            else:
                t.not_mapped.append(value)
    if chip is None:
        t.notes.append("The .ioc file names no MCU (Mcu.UserName).")
    return [t]


def _ioc_peripheral(ip: str) -> str | None:
    """CubeMX instance name to a peripheral name: I2C1 -> i2c, USB_OTG_FS -> usb_otg_fs."""
    name = ip.strip().lower()
    for candidate in (name, re.sub(r"\d+$", "", name), re.sub(r"\d+$", "", name.split("_")[0])):
        canonical = canonical_peripheral(candidate) if candidate else None
        if canonical:
            return canonical
    return None


# --- PlatformIO --------------------------------------------------------------


def _read_platformio(root: Path, rel: str) -> list[Target]:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(_read(root, rel))
    except configparser.Error as exc:
        return [Target(rel, "platformio", None, notes=[f"platformio.ini could not be read: {exc}"])]
    common = parser["env"] if parser.has_section("env") else {}
    out = []
    for section in parser.sections():
        if not section.startswith("env:"):
            continue
        env = parser[section]
        mcu = env.get("board_build.mcu") or common.get("board_build.mcu")
        board = env.get("board") or common.get("board")
        t = Target(f"{rel} [{section}]", "platformio", mcu.strip() if mcu else None)
        if not mcu:
            if board:
                t.board = (board.strip(), "platformio")
            else:
                t.notes.append("No board or board_build.mcu.")
        out.append(t)
    return out


# --- ESP-IDF -----------------------------------------------------------------


def _read_sdkconfig(root: Path, rel: str) -> list[Target]:
    kv = _key_values(_read(root, rel))
    target = kv.get("CONFIG_IDF_TARGET")
    if not target:
        return []  # an sdkconfig.defaults that sets no target says nothing about the chip
    t = Target(rel, "esp-idf", target)
    for option, names in SDKCONFIG_PERIPHERALS.items():
        if kv.get(option) == "y":
            t.peripherals.extend(names)
    t.notes.append(
        "sdkconfig names no drivers such as I2C or SPI; pass each peripheral you code for "
        "to check_before_coding."
    )
    return [t]


# --- Zephyr ------------------------------------------------------------------


def _read_zephyr(root: Path, rel: str) -> list[Target]:
    kv = _key_values(_read(root, rel))
    folder = (root / rel).parent
    chip = None
    notes = []
    dot_config = _safe_file(root, folder / "build" / "zephyr" / ".config")
    if dot_config is not None:
        built = _key_values(dot_config.read_text(encoding="utf-8", errors="replace"))
        chip = built.get("CONFIG_SOC") or None
        kv = {**built, **kv}
    board = _cmake_board(root, folder) if chip is None else None
    if chip is None and not board:
        notes.append("No build/zephyr/.config, so the chip is unknown: build once or pass the part number.")
    t = Target(rel, "zephyr", chip, notes=notes)
    if board:
        t.board = (board, "zephyr")
    for option, names in ZEPHYR_PERIPHERALS.items():
        if kv.get(option) == "y":
            t.peripherals.extend(names)
    return [t]


def _cmake_board(root: Path, folder: Path) -> str | None:
    cmake = _safe_file(root, folder / "CMakeLists.txt")
    if cmake is None:
        return None
    m = re.search(r"set\s*\(\s*BOARD\s+\"?([\w/@.-]+)\"?", cmake.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else None


_READERS = {
    "stm32cubemx": _read_ioc,
    "platformio": _read_platformio,
    "esp-idf": _read_sdkconfig,
    "zephyr": _read_zephyr,
}
