"""check_project: read a firmware project's own files and say which errata to check.

The reader looks for four kinds of project file and takes from each the chip
and the peripherals the project turns on:

- STM32CubeMX ``*.ioc``: ``Mcu.UserName`` (or ``Mcu.Name``) and the ``Mcu.IPn``
  lines, one per enabled peripheral instance (``I2C1``, ``USART2``, ...).
- PlatformIO ``platformio.ini``: ``board_build.mcu`` of each ``[env:...]``, or
  the chip of its ``board`` from the board list (``data/boards.yaml``); values
  come through ``extends`` and ``[env]`` and ``${section.option}`` is filled in.
- ESP-IDF ``sdkconfig`` (or ``sdkconfig.defaults``): ``CONFIG_IDF_TARGET``, the
  lowest revision the build runs on (``CONFIG_ESP_REV_MIN_FULL``, which leaves
  out errata fixed before it) and a few options that turn on a block
  (``CONFIG_BT_ENABLED``, ``CONFIG_SPIRAM``, ...).
- Zephyr / nRF Connect SDK: ``prj.conf`` for the drivers (``CONFIG_I2C=y``, ...),
  and the chip from ``build/zephyr/.config`` (``build/<app>/zephyr/.config``
  with sysbuild) (``CONFIG_SOC``) when the project
  has been built, otherwise from the board that ``CMakeLists.txt`` sets, through
  the board list; devicetree nodes with ``status = "okay"`` in the overlays
  and in ``build/zephyr/zephyr.dts`` add their peripherals.

Each target says where the chip was found (``found_at``), how sure that is
(``confidence``) and which errata of its peripherals have a high impact.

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

from mcu_errata_mcp.core import ErrataDataset, ErrataRecord
from mcu_errata_mcp.core.errors import McuErrataMcpError
from mcu_errata_mcp.core.resolve import record_applies_to_part, resolve_chip, resolve_revision
from mcu_errata_mcp.core.vocabulary import canonical_peripheral

from .peripherals import expand_name, match_kind

MAX_FILE_BYTES = 1_000_000
MAX_ENTRIES = 20_000
MAX_DEPTH = 6
MAX_TARGETS = 20
# Folders that hold dependencies, caches or tool state, not the project's own files.
# managed_components: ESP-IDF's component manager copies components there, with
# their own example projects (sdkconfig.defaults, prj.conf) that are not the user's.
SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__", ".pio", ".cache",
    "managed_components",
}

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

ASK_NOTE = (
    "Ask the user for the exact part number (as printed on the chip or the board's "
    "documentation, e.g. STM32F407VGT6) and pass it to check_before_coding."
)
UNSUPPORTED_NOTE = (
    "No project file this tool reads was found: STM32CubeMX .ioc, platformio.ini, "
    "ESP-IDF sdkconfig, or Zephyr prj.conf. " + ASK_NOTE
)
# Impact classes listed by name in each target's high_impact list.
HIGH_IMPACT = ("data_corruption", "hang_or_reset", "security", "hardware_damage")
MAX_HIGH_IMPACT = 10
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
    line: int | None = None  # line of ``file`` that names the chip or board
    found_in: tuple[str, int | None] | None = None  # another file that names it (Zephyr)
    confidence: str = "exact"  # "inferred" when the chip comes from a board name or a fallback field
    revision: str | None = None  # silicon revision the project file gives, as written
    revision_note: str | None = None


def check_project(dataset: ErrataDataset, path: str) -> dict[str, Any]:
    """The answer of the check_project tool for ``path``."""
    root = _project_root(path)
    files, truncated = _walk(root)
    targets: list[Target] = []
    for rel, kind in files:
        targets.extend(_READERS[kind](root, rel))
    limit_note = (
        f"The folder has more than {MAX_ENTRIES} files and folders; reading stopped there, so "
        "project files after that point were not read. Pass the project's own folder."
    )
    if not targets:
        notes = ([limit_note] if truncated else []) + [UNSUPPORTED_NOTE]
        return {"path": path, "status": "unsupported", "targets": [], "notes": notes}
    notes = [NEXT_STEP_NOTE]
    if truncated:
        notes.append(limit_note)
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
    confidence = t.confidence
    if t.found_in is not None:
        out["found_at"] = _place(*t.found_in)
    elif t.line is not None:
        out["found_at"] = _place(t.file.split(" [", 1)[0], t.line)
    if t.chip_name is None and t.board is not None:
        name, ecosystem = t.board
        found = dataset.boards_named(name, ecosystem)
        label = "PlatformIO" if ecosystem == "platformio" else "Zephyr"
        if found:
            t.chip_name = found[0].chip
            out["chip_name"] = t.chip_name
            out["board"] = name
            confidence = "inferred"
            notes.append(
                f"Chip read from {label} board {name!r}: {found[0].source_url}. A board does not fix "
                "the silicon revision; read it on the chip (get_revision_check) or ask the user."
            )
        else:
            notes.append(f"{label} board {name!r} is not in the board list (boards.yaml). " + ASK_NOTE)
    if t.chip_name:
        # Zephyr names the core in CONFIG_SOC for multi-core parts ("nrf5340_cpuapp").
        for name in dict.fromkeys((t.chip_name, t.chip_name.split("_")[0])):
            try:
                info = resolve_chip(dataset, name)
                break
            except McuErrataMcpError as exc:
                error = exc
        if info is None:
            notes.append(f"{t.chip_name}: {error} " + ASK_NOTE)
    if info is not None:
        out["chip"] = {"vendor": info.vendor, "family": info.family, "part_numbers": list(info.part_numbers)}
        out["confidence"] = confidence
    earliest = _earliest_revision(dataset, info, t, out, notes) if info is not None else None
    counts: dict[str, int] = {}
    high: list[str] = []
    if info is not None:
        chip_records = dataset.records_for_chip(info)
        for p in sorted(set(t.peripherals)):
            records = [
                r
                for r in errata_for_peripheral(chip_records, p)
                if record_applies_to_part(r, t.chip_name or "", info) and _from(r, info, earliest)
            ]
            if records:
                counts[p] = len(records)
            high += [r.id for r in records if r.impact is not None and r.impact.value in HIGH_IMPACT]
    out["peripherals"] = sorted(set(t.peripherals))
    out["errata"] = counts
    if high:
        out["high_impact"] = high[:MAX_HIGH_IMPACT]
        if len(high) > MAX_HIGH_IMPACT:
            notes.append(f"{len(high)} high-impact errata; the first {MAX_HIGH_IMPACT} are listed.")
    if t.not_mapped:
        out["not_mapped"] = sorted(set(t.not_mapped))
    if notes:
        out["notes"] = notes
    return out


def errata_for_peripheral(records: list[ErrataRecord], peripheral: str) -> list[ErrataRecord]:
    """The records check_before_coding lists for ``peripheral``: its direct errata
    and those tagged with it (an ESP32 cache erratum tagged "psram"), in the same
    order of match kind."""
    words = expand_name(peripheral)[0]
    direct, related = [], []
    for r in records:
        kind = match_kind(r, words)
        if kind == "peripheral":
            direct.append(r)
        elif kind == "related":
            related.append(r)
    return direct + related


def _place(file: str, line: int | None) -> str:
    return f"{file}:{line}" if line is not None else file


def _earliest_revision(dataset: ErrataDataset, info, t: Target, out: dict[str, Any], notes: list[str]) -> int | None:
    """Index in the revision map of the lowest revision the project file allows, if it gives one."""
    if t.revision is None:
        return None
    try:
        rev = resolve_revision(dataset, info, t.revision)
    except McuErrataMcpError as exc:
        rev = _lowest_from(info, t.revision)
        if rev is None:
            notes.append(f"Revision {t.revision!r} not read: {exc}")
            return None
    out["silicon_revision"] = rev.name
    if t.revision_note:
        notes.append(t.revision_note)
    return [r.name for r in info.revisions].index(rev.name)


def _from(record, info, earliest: int | None) -> bool:
    """False when ``earliest`` is set and every revision the record affects comes before it."""
    if earliest is None or not record.affected_silicon_revisions:
        return True
    order = {r.name: i for i, r in enumerate(info.revisions)}
    return any(order.get(name, earliest) >= earliest for name in record.affected_silicon_revisions)


def _lowest_from(info, value: str):
    """The lowest revision of ``info`` at or after a 'vM.X' minimum that is not
    itself a revision name (CONFIG_ESP_REV_MIN_FULL=3 on a chip whose first
    revision is v0.4), or None."""
    m = re.fullmatch(r"v(\d+)\.(\d+)", value)
    if not m:
        return None
    floor = (int(m.group(1)), int(m.group(2)))
    for r in info.revisions:
        v = re.fullmatch(r"v(\d+)\.(\d+)", r.name)
        if v and (int(v.group(1)), int(v.group(2))) >= floor:
            return r
    return None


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
    return _walk(root)[0]


def _walk(root: Path) -> tuple[list[tuple[str, str]], bool]:
    """The project files found, and whether the walk stopped at MAX_ENTRIES."""
    seen = 0
    found: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        depth = len(here.relative_to(root).parts)
        seen += len(dirnames) + len(filenames)
        if seen > MAX_ENTRIES:
            return found, True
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
    return found, False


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


def _line_of(text: str, key: str) -> int | None:
    """1-based number of the first line that sets ``key`` (``key=`` or ``key =``)."""
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for n, line in enumerate(text.splitlines(), 1):
        if pattern.match(line):
            return n
    return None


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
    text = _read(root, rel)
    kv = _key_values(text)
    key = "Mcu.UserName" if kv.get("Mcu.UserName") else "Mcu.Name"
    chip = kv.get(key) or None
    t = Target(rel, "stm32cubemx", chip, line=_line_of(text, key))
    if key == "Mcu.Name":
        t.confidence = "inferred"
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
    # PlatformIO allows "board = nucleo_f401re ; my board": an inline comment
    # after whitespace. It has no %-interpolation; ${section.option} is read below.
    parser = configparser.ConfigParser(
        interpolation=None, strict=False, inline_comment_prefixes=(";",)
    )
    text = _read(root, rel)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        return [Target(rel, "platformio", None, notes=[f"platformio.ini could not be read: {exc}"])]
    out = []
    for section in parser.sections():
        if not section.startswith("env:"):
            continue
        mcu = _pio_option(parser, section, "board_build.mcu")
        board = _pio_option(parser, section, "board")
        t = Target(f"{rel} [{section}]", "platformio", mcu or None)
        key = "board_build.mcu" if mcu else "board"
        t.line = _ini_line(text, _pio_owner(parser, section, key), key)
        if not mcu:
            if board:
                t.board = (board, "platformio")
            else:
                t.notes.append("No board or board_build.mcu. " + ASK_NOTE)
        out.append(t)
    return out


_PIO_VAR = re.compile(r"\$\{([^}.]+)\.([^}]+)\}")


def _pio_sections(parser: configparser.ConfigParser, section: str, depth: int = 0) -> list[str]:
    """``section``, then the sections it ``extends`` (in order, recursively), then [env]."""
    out = [section]
    if depth < 8 and parser.has_option(section, "extends"):
        for base in parser.get(section, "extends").replace("\n", ",").split(","):
            base = base.strip()
            if base and parser.has_section(base) and base not in out:
                out += [s for s in _pio_sections(parser, base, depth + 1) if s not in out]
    if parser.has_section("env") and "env" not in out:
        out.append("env")
    return out


def _pio_owner(parser: configparser.ConfigParser, section: str, key: str) -> str:
    """The section whose own ``key`` line ``section`` uses."""
    for s in _pio_sections(parser, section):
        if parser.has_option(s, key):
            return s
    return section


def _pio_option(parser: configparser.ConfigParser, section: str, key: str) -> str | None:
    """``key`` of an [env:...] as PlatformIO reads it: from the section, the sections
    it extends or [env], with ${section.option} and ${this.option} filled in."""
    owner = _pio_owner(parser, section, key)
    if not parser.has_option(owner, key):
        return None
    value = parser.get(owner, key)
    for _ in range(8):
        if "${" not in value:
            break

        def fill(m: re.Match[str]) -> str:
            sec, opt = m.group(1).strip(), m.group(2).strip()
            if sec == "sysenv":
                return m.group(0)
            if sec == "this":
                return _pio_option(parser, section, opt) or ""
            if parser.has_option(sec, opt):
                return parser.get(sec, opt)
            return ""

        value = _PIO_VAR.sub(fill, value)
    value = value.strip()
    return value or None


def _ini_line(text: str, section: str, key: str) -> int | None:
    """1-based line of ``key`` inside ``[section]`` of an ini file."""
    inside = False
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for n, line in enumerate(text.splitlines(), 1):
        head = re.match(r"^\s*\[([^\]]+)\]", line)
        if head:
            inside = head.group(1).strip() == section
        elif inside and pattern.match(line):
            return n
    return None


# --- ESP-IDF -----------------------------------------------------------------


def _read_sdkconfig(root: Path, rel: str) -> list[Target]:
    text = _read(root, rel)
    kv = _key_values(text)
    target = kv.get("CONFIG_IDF_TARGET")
    if not target:
        return []  # an sdkconfig.defaults that sets no target says nothing about the chip
    t = Target(rel, "esp-idf", target, line=_line_of(text, "CONFIG_IDF_TARGET"))
    rev = kv.get("CONFIG_ESP_REV_MIN_FULL")
    if rev and rev.isdigit():
        # The lowest revision the build runs on, always in ESP-IDF's MXX form
        # (301 = v3.1, 3 = v0.3, 0 = v0.0), not the revision of a given chip.
        n = int(rev)
        t.revision = f"v{n // 100}.{n % 100}"
        t.revision_note = (
            f"CONFIG_ESP_REV_MIN_FULL={rev} ({t.revision}): the build runs on this revision or "
            "later, so errata fixed before it are left out."
        )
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
    found_at = None
    build = _zephyr_build(root, folder)
    dot_config = _safe_file(root, build / ".config") if build is not None else None
    if dot_config is not None:
        built_text = dot_config.read_text(encoding="utf-8", errors="replace")
        built = _key_values(built_text)
        chip = built.get("CONFIG_SOC") or None
        if chip:
            found_at = (dot_config.relative_to(root).as_posix(), _line_of(built_text, "CONFIG_SOC"))
        kv = {**built, **kv}
    board = _cmake_board(root, folder) if chip is None else None
    if chip is None and not board:
        notes.append(
            "No build/zephyr/.config (or build/<app>/zephyr/.config with sysbuild), so the chip "
            "is unknown: build once or pass the part number. " + ASK_NOTE
        )
    t = Target(rel, "zephyr", chip, notes=notes)
    if board:
        t.board = (board[0], "zephyr")
        found_at = (board[1], board[2])
    t.found_in = found_at
    for option, names in ZEPHYR_PERIPHERALS.items():
        if kv.get(option) == "y":
            t.peripherals.extend(names)
    for name in _devicetree_okay(root, folder, build):
        if name not in t.peripherals:
            t.peripherals.append(name)
    return [t]


# The node name or label right before a "{": "i2c0", "&uart1", "spi1: spi@40003000".
_DT_HEAD = re.compile(r"(?:([\w,.-]+)\s*:\s*)?(&?[A-Za-z_][\w,.-]*)(?:@[0-9a-fA-F]+)?\s*$")
_DT_OKAY = re.compile(r'^\s*status\s*=\s*"okay"\s*;', re.M)


# Images that sysbuild builds beside the application: bootloaders and the
# network-core firmware of nRF Connect SDK, not the user's own application.
_SYSBUILD_OTHER_IMAGES = frozenset(
    {"mcuboot", "b0", "b0n", "s0", "s1", "hci_ipc", "ipc_radio", "empty_net_core",
     "multiprotocol_rpmsg", "rpc_host", "802154_rpmsg", "_sysbuild"}
)


def _zephyr_build(root: Path, folder: Path) -> Path | None:
    """The ``zephyr`` folder of the application's build: ``build/zephyr`` or, with
    sysbuild (nRF Connect SDK 2.7 and later), ``build/<app>/zephyr``, where <app>
    is the project folder's name or the only image that is not a bootloader or
    network-core image."""
    build = folder / "build"
    if _safe_file(root, build / "zephyr" / ".config") is not None:
        return build / "zephyr"
    named = build / folder.name / "zephyr"
    if _safe_file(root, named / ".config") is not None:
        return named
    if build.is_dir() and not build.is_symlink():
        images = [
            d / "zephyr"
            for d in sorted(build.iterdir())
            if d.is_dir() and not d.is_symlink() and d.name not in _SYSBUILD_OTHER_IMAGES
            and _safe_file(root, d / "zephyr" / ".config") is not None
        ]
        if len(images) == 1:
            return images[0]
    return None


def _devicetree_okay(root: Path, folder: Path, build: Path | None = None) -> list[str]:
    """Peripheral names of the devicetree nodes with status = "okay".

    Read from the project's overlays (``*.overlay``, ``boards/*.overlay``) and,
    once built, ``zephyr.dts`` of the build (``build/zephyr`` or, with
    sysbuild, ``build/<app>/zephyr``). A node counts when its own name or
    label, without its instance number, is a peripheral name of the vocabulary
    (``i2c0``, ``&uart1``, ``spi@40003000`` with label ``spi1``).
    """
    files = sorted(folder.glob("*.overlay")) + sorted((folder / "boards").glob("*.overlay"))
    files.append((build or folder / "build" / "zephyr") / "zephyr.dts")
    names: list[str] = []
    for f in files:
        safe = _safe_file(root, f)
        if safe is None:
            continue
        text = re.sub(r"/\*.*?\*/|//[^\n]*", "", safe.read_text(encoding="utf-8", errors="replace"), flags=re.S)
        for node, body in _dt_nodes(text):
            if not _DT_OKAY.search(body):
                continue
            base = re.sub(r"[0-9_]+$", "", node.lstrip("&").split("@")[0].split(":")[-1])
            name = canonical_peripheral(base)
            if name and name not in names:
                names.append(name)
    return names


def _dt_nodes(text: str) -> list[tuple[str, str]]:
    """(node name or label, its own body without child nodes) for each node.

    One pass over the braces: each "{" opens a node named by the words just
    before it (at most 256 characters back, after the previous "{", "}" or
    ";"), each "}" closes the innermost one. Linear in the file size, so a
    large or odd file (one long word, no braces) is read quickly.
    """
    out: list[tuple[str, str]] = []
    stack: list[list] = []  # [name, parts, start of the text not yet in parts]
    boundary = 0
    for m in re.finditer(r"[{};]", text):
        ch, pos = m.group(), m.start()
        if ch == ";":
            boundary = pos + 1
            continue
        if ch == "{":
            head_start = max(boundary, pos - 256)
            head = _DT_HEAD.search(text, head_start, pos)
            name = (head.group(1) or head.group(2)) if head else ""
            if stack:
                stack[-1][1].append(text[stack[-1][2] : head.start() if head else pos])
            stack.append([name, [], pos + 1])
        else:
            if stack:
                name, parts, seg = stack.pop()
                parts.append(text[seg:pos])
                out.append((name, "".join(parts)))
                if stack:
                    stack[-1][2] = pos + 1
        boundary = pos + 1
    return out


def _cmake_board(root: Path, folder: Path) -> tuple[str, str, int | None] | None:
    """(board, CMakeLists.txt path, line) of a ``set(BOARD ...)``."""
    cmake = _safe_file(root, folder / "CMakeLists.txt")
    if cmake is None:
        return None
    text = cmake.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"set\s*\(\s*BOARD\s+\"?([\w/@.-]+)\"?", text)
    if not m:
        return None
    return m.group(1), cmake.relative_to(root).as_posix(), text.count("\n", 0, m.start()) + 1


_READERS = {
    "stm32cubemx": _read_ioc,
    "platformio": _read_platformio,
    "esp-idf": _read_sdkconfig,
    "zephyr": _read_zephyr,
}
