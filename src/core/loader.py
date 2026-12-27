"""Load and query the errata data set.

Public interface (schema v0.2). The query layer builds on ``ErrataDataset``:

    dataset = load_dataset()                       # validates everything under data/
    dataset.chips()                                # -> list[ChipInfo]
    chip = dataset.find_chip("STM32F407VG")        # -> ChipInfo (or raises)
    dataset.records_for_chip(chip, silicon_revision="A", peripheral="adc")
    dataset.resolve_revision(chip, "0x1000")       # REV_ID value -> SiliconRevision | None
    dataset.revisions_for_id_value(chip, "0x100F") # -> every revision with that value
    dataset.get_record("st-stm32f4-adc-...")       # -> ErrataRecord | None

Data layout: ``data/<vendor>/<family>/*.yaml``. Each file has ``kind: errata``
or ``kind: revision_map``. Records must be covered by a revision map of the same
vendor and family, and may only name revisions defined there.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from . import index as _index
from .boards import BOARDS_FILE, Board, board_names, board_title_key, load_boards
from .errors import (
    AmbiguousChipError,
    DataValidationError,
    McuErrataMcpError,
    UnknownChipError,
    UnknownRevisionError,
    ValidationProblem,
)
from .models import (
    ChipInfo,
    DateCode,
    Detectability,
    ErrataRecord,
    HandledBy,
    IdEncoding,
    IdSource,
    Impact,
    RegisterRead,
    FieldCondition,
    RevisionBit,
    RevisionBits,
    RevisionException,
    RevisionMap,
    SiliconRevision,
    SourceRef,
    Workaround,
    WorkaroundStatus,
)
from .schema import package_dir, validate_document
from .vocabulary import canonical_peripherals, peripheral_vocabulary

DATA_DIR_ENV = "MCU_ERRATA_MCP_DATA_DIR"
# The variable before the rename, still read when the new one is not set.
LEGACY_DATA_DIR_ENV = "ERRATA_GUARD_DATA_DIR"


# --------------------------------------------------------------------------- #
# Part-number matching
# --------------------------------------------------------------------------- #


# Chip lookup asks the same (query, pattern) pairs on every call; both are
# plain strings, so the answers are cached.
@lru_cache(maxsize=1 << 18)
def part_matches(query: str, pattern: str) -> bool:
    """True if a user-supplied part number refers to a part covered by ``pattern``.

    ``pattern`` is a part number as stored in the data: a lower-case ``x`` is a
    single-character wildcard and everything else matches case-insensitively.
    The query may be more specific than the pattern ("STM32F407VGT6" matches
    "STM32F407xx") or a leading part of it ("STM32F407" matches "STM32F407xx").
    """
    q = query.strip().upper()
    if not q:
        return False
    n = min(len(q), len(pattern))
    if len(q) < len(pattern) and n < _fixed_prefix_len(pattern):
        # The query stops inside the fixed part of the pattern: too vague.
        return False
    return all(pattern[i] == "x" or pattern[i].upper() == q[i] for i in range(n))


@lru_cache(maxsize=1 << 18)
def match_specificity(query: str, pattern: str) -> int | None:
    """How specifically ``query`` matches ``pattern``: the number of fixed (non-wildcard)
    pattern characters it matched, or None when it does not match.

    Used to prefer "ESP32-S3" over "ESP32" for the query "ESP32-S3-WROOM-1".
    """
    if not part_matches(query, pattern):
        return None
    n = min(len(query.strip()), len(pattern))
    return sum(1 for i in range(n) if pattern[i] != "x")


def chip_match(chip: ChipInfo, query: str) -> int | None:
    """Best specificity of ``query`` against a chip group, honouring its exclusions."""
    if chip.revision_map.excludes(query):
        return None
    scores = [s for p in chip.part_numbers if (s := match_specificity(query, p)) is not None]
    return max(scores) if scores else None


def patterns_overlap(a: str, b: str) -> bool:
    """True if two stored part-number patterns can describe the same part."""
    n = min(len(a), len(b))
    return all(
        a[i] == "x" or b[i] == "x" or a[i].upper() == b[i].upper() for i in range(n)
    )


def _fixed_prefix_len(pattern: str) -> int:
    i = pattern.find("x")
    return len(pattern) if i < 0 else i


# --------------------------------------------------------------------------- #
# Revision values
# --------------------------------------------------------------------------- #

_VERSION_RE = re.compile(r"^v?([0-9]+)\.([0-9]+)$")


def normalize_id_value(
    value: str | int, encoding: IdEncoding | str = IdEncoding.RAW
) -> str | None:
    """Canonical form of a revision ID value, so equal values compare equal.

    With ``encoding="raw"`` (default) integers, hex or decimal, become lower-case
    hex ('0x1000', '4096' and 4096 all give '0x1000') and versions become
    'v<major>.<minor>' ('3.0' -> 'v3.0').

    With ``encoding="major_minor_mxx"`` an integer M*100+X stands for version
    vM.X (301 and '301' give 'v3.1'); integers below 100 return None because they
    are ambiguous (older ESP-IDF releases reported only the major number).

    With ``encoding="build_code_letter"`` the value is a build code and the
    result is its hardware version letter; see ``build_code_letter``.
    """
    encoding = IdEncoding(encoding)
    if isinstance(value, bool):
        raise TypeError("revision value must be a string or an integer")
    if encoding is IdEncoding.BUILD_CODE_LETTER:
        return build_code_letter(value)
    if isinstance(value, int):
        number: int | None = value
        text = str(value)
    else:
        text = value.strip().lower()
        m = _VERSION_RE.match(text)
        if m:
            return f"v{int(m.group(1))}.{int(m.group(2))}"
        try:
            number = int(text, 0)
        except ValueError:
            return text
    if encoding is IdEncoding.MAJOR_MINOR_MXX:
        if number < 100:
            return None
        return f"v{number // 100}.{number % 100}"
    return hex(number)


_VARIANT_TEXT = re.compile(r"^[A-Z]{2}([A-Z])[0-9A-Z]$")  # FICR INFO.VARIANT: 'AAF0'
# Build code: hardware version letter, then two characters; the second may be a
# letter when the third is a digit (nRF52832 revision 2 also ships as 'EA0').
_CODE_TAIL = r"(?:[0-9X][0-9A-Z]?|[A-Z][0-9])"
_BUILD_CODE = re.compile(rf"^([A-Z]){_CODE_TAIL}$")  # 'F00', 'Fx0', 'F0', 'EA0'
_MARKING = re.compile(  # 'QIAA-F00', 'QIAAF0', 'nRF52840-QIAA-F0', 'CIAA-EA0'
    rf"^(?:N(?:RF)?[0-9]{{5}}[-\s]*)?[A-Z]{{2}}[A-Z]{{2}}[-\s]*([A-Z]){_CODE_TAIL}$"
)


def build_code_letter(value: str | int) -> str | None:
    """The hardware version letter of a Nordic build code, lower case, or None.

    Nordic names a silicon revision by the first build code character (nRF52840
    revision 3 is build code Fx0). Accepted: the letter ('F'); a build code
    ('F00', 'Fx0'); a marking line ('QIAA-F00', 'QIAAF0'); FICR INFO.VARIANT as
    text ('AAF0') or as the register word (0x41414630). The word holds four
    ASCII characters; the byte order is the one that reads as letters first,
    and a word that reads that way in neither or both orders gives None.
    """
    if isinstance(value, int):
        return _variant_word_letter(value)
    text = value.strip().upper()
    if re.fullmatch(r"0X[0-9A-F]{1,8}", text):
        return _variant_word_letter(int(text, 16))
    if re.fullmatch(r"[0-9]{6,10}", text):  # the word in decimal, as str(int) gives it
        return _variant_word_letter(int(text))
    if re.fullmatch(r"[A-Z]", text):
        return text.lower()
    for pattern in (_VARIANT_TEXT, _BUILD_CODE, _MARKING):
        m = pattern.match(text)
        if m:
            return m.group(1).lower()
    return None


def _variant_word_letter(word: int) -> str | None:
    if not 0 <= word <= 0xFFFFFFFF:
        return None
    raw = word.to_bytes(4, "big")
    found = set()
    for chars in (raw, raw[::-1]):
        try:
            text = chars.decode("ascii")
        except UnicodeDecodeError:
            continue
        m = _VARIANT_TEXT.match(text)
        if m:
            found.add(m.group(1).lower())
    return found.pop() if len(found) == 1 else None


# --------------------------------------------------------------------------- #
# Data set
# --------------------------------------------------------------------------- #


class ErrataDataset:
    """All errata records and revision maps, validated and indexed. Read-only."""

    def __init__(
        self,
        records: Iterable[ErrataRecord],
        revision_maps: Iterable[RevisionMap],
        boards: Iterable[Board] = (),
    ):
        self.boards: tuple[Board, ...] = tuple(boards)
        self._boards_by_name: dict[str, list[Board]] = {}
        self._boards_by_title: dict[str, list[Board]] = {}
        for b in self.boards:
            self._boards_by_name.setdefault(b.id.lower(), []).append(b)
            if b.name:
                self._boards_by_title.setdefault(board_title_key(b.name), []).append(b)
        self.records: tuple[ErrataRecord, ...] = tuple(sorted(records, key=lambda r: r.id))
        self.revision_maps: tuple[RevisionMap, ...] = tuple(revision_maps)
        self._by_id = {r.id: r for r in self.records}
        # Records each revision map covers, keyed by the map object's id(): the
        # maps live as long as the data set, and every tool call needs this list.
        covered: dict[int, list[ErrataRecord]] = {id(m): [] for m in self.revision_maps}
        for r, maps in zip(self.records, _covering_maps(self.revision_maps, self.records)):
            for m in maps:
                covered[id(m)].append(r)
        self._covered: dict[int, tuple[RevisionMap, tuple[ErrataRecord, ...]]] = {
            id(m): (m, tuple(covered[id(m)])) for m in self.revision_maps
        }
        self._chips = tuple(
            ChipInfo(
                vendor=m.vendor,
                family=m.family,
                part_numbers=m.part_numbers,
                revision_map=m,
                errata_count=len(self._covered[id(m)][1]),
            )
            for m in self.revision_maps
        )
        self._sorted_chips = tuple(sorted(self._chips, key=lambda c: c.key))
        # find_chips answers by query; the data set never changes.
        self._found: dict[str, tuple[ChipInfo, ...]] = {}

    # -- boards ------------------------------------------------------------- #

    def boards_named(self, name: str, ecosystem: str | None = None) -> list[Board]:
        """Boards called ``name`` (see ``boards.board_names``), optionally of one build system."""
        for key in board_names(name):
            found = [
                b for b in self._boards_by_name.get(key, []) if ecosystem is None or b.ecosystem == ecosystem
            ]
            if found:
                return found
        # The full name as the definition gives it ("Nucleo F401RE", "Raspberry Pi Pico 2").
        found = [
            b for b in self._boards_by_title.get(board_title_key(name), []) if ecosystem is None or b.ecosystem == ecosystem
        ]
        return found

    # -- chips -------------------------------------------------------------- #

    def chips(self, vendor: str | None = None) -> list[ChipInfo]:
        """All chip groups, optionally for one vendor, sorted by vendor/family/part."""
        if vendor is None:
            return list(self._sorted_chips)
        wanted = vendor.lower()
        return [c for c in self._sorted_chips if c.vendor == wanted]

    def find_chips(self, part_number: str) -> list[ChipInfo]:
        """Chip groups that match ``part_number``, most specific match first.

        Groups whose revision map excludes the part (``excluded_part_prefixes``)
        are left out. May be empty or hold several groups.
        """
        hit = self._found.get(part_number)
        if hit is None:
            scored = [
                (s, c) for c in self._sorted_chips if (s := chip_match(c, part_number)) is not None
            ]
            scored.sort(key=lambda sc: (-sc[0], sc[1].key))
            hit = tuple(c for _, c in scored)
            if len(self._found) < 4096:
                self._found[part_number] = hit
        return list(hit)

    def find_chip(self, part_number: str) -> ChipInfo:
        """The one chip group for ``part_number``.

        When several groups match, the most specific match wins ("ESP32-S3" over
        "ESP32" for "ESP32-S3-WROOM-1"). Raises UnknownChipError if none matches
        and AmbiguousChipError if the best matches tie.
        """
        scored = [(s, c) for c in self.chips() if (s := chip_match(c, part_number)) is not None]
        if not scored:
            raise UnknownChipError(part_number, self.known_part_numbers())
        best = max(s for s, _ in scored)
        top = [c for s, c in scored if s == best]
        if len(top) > 1:
            raise AmbiguousChipError(
                part_number, [c.key for c in top], [c.revision_map.device_id for c in top]
            )
        return top[0]

    def known_part_numbers(self) -> list[str]:
        return sorted({p for c in self._chips for p in c.part_numbers})

    # -- revisions ---------------------------------------------------------- #

    def get_revision(self, chip: ChipInfo, name: str) -> SiliconRevision:
        """Look up a revision by name or alias (case-insensitive).

        Raises UnknownRevisionError if the chip has no such revision.
        """
        wanted = name.strip().upper()
        for rev in chip.revisions:
            if any(n.upper() == wanted for n in rev.names()):
                return rev
        raise UnknownRevisionError(
            ",".join(chip.part_numbers), name, [r.name for r in chip.revisions]
        )

    def resolve_revision(self, chip: ChipInfo, id_value: str | int) -> SiliconRevision | None:
        """Map a value read from the chip (e.g. DBGMCU_IDCODE.REV_ID) to its revision.

        The revision map's ``id_encoding`` decides how integers are read. Returns
        None when no revision has that value, when the value is ambiguous under
        the encoding (see ``normalize_id_value``), or when several revisions share
        the value (ES0182 gives revisions Y and 4 the same REV_ID); use
        ``revisions_for_id_value`` to see them.
        """
        found = self.revisions_for_id_value(chip, id_value)
        return found[0] if len(found) == 1 else None

    def revisions_for_id_value(
        self, chip: ChipInfo, id_value: str | int
    ) -> list[SiliconRevision]:
        """Every revision whose ``id_value`` (or one of its ``other_id_values``)
        equals the value read from the chip, oldest first. More than one when
        the source document gives several revisions the same value."""
        encoding = chip.revision_map.id_encoding
        wanted = normalize_id_value(id_value, encoding)
        if wanted is None:
            return []
        return [
            rev
            for rev in chip.revisions
            if any(normalize_id_value(v, encoding) == wanted for v in rev.id_values())
        ]

    # -- records ------------------------------------------------------------ #

    def get_record(self, errata_id: str) -> ErrataRecord | None:
        return self._by_id.get(errata_id.strip().lower())

    def records_for_chip(
        self,
        chip: ChipInfo,
        *,
        silicon_revision: str | None = None,
        peripheral: str | None = None,
    ) -> list[ErrataRecord]:
        """Errata for a chip group, optionally narrowed to one revision and/or peripheral.

        ``silicon_revision`` is a revision name or alias; unknown names raise
        UnknownRevisionError rather than silently returning nothing.
        """
        m = chip.revision_map
        cached = self._covered.get(id(m))
        if cached is not None and cached[0] is m:
            records = list(cached[1])
        else:
            records = [r for r in self.records if _covers(m, r)]
        if silicon_revision is not None:
            rev = self.get_revision(chip, silicon_revision)
            records = [r for r in records if r.affects(rev.name)]
        if peripheral is not None:
            p = peripheral.strip().lower()
            wanted = canonical_peripherals(p) or (p,)
            records = [r for r in records if r.peripheral in wanted]
        return records

    def peripherals(self, chip: ChipInfo) -> list[str]:
        return sorted({r.peripheral for r in self.records_for_chip(chip)})


def _covers(m: RevisionMap, r: ErrataRecord) -> bool:
    return (
        m.vendor == r.vendor
        and m.family == r.family
        and any(
            patterns_overlap(a, b) and not m.excludes(b)
            for a in m.part_numbers
            for b in r.part_numbers
        )
    )


def _covering_maps(
    maps: Iterable[RevisionMap], records: Iterable[ErrataRecord]
) -> list[tuple[RevisionMap, ...]]:
    """For each record, in order, the maps that cover it, in map order.

    ``_covers`` only looks at maps of the record's own vendor and family, and
    only at the record's vendor, family and part numbers, so maps are grouped
    by family and the answer is reused for records with the same parts. This
    keeps loading linear in the number of records instead of maps x records.
    """
    by_family: dict[tuple[str, str], list[RevisionMap]] = {}
    for m in maps:
        by_family.setdefault((m.vendor, m.family), []).append(m)
    memo: dict[tuple[str, str, tuple[str, ...]], tuple[RevisionMap, ...]] = {}
    out: list[tuple[RevisionMap, ...]] = []
    for r in records:
        key = (r.vendor, r.family, r.part_numbers)
        hit = memo.get(key)
        if hit is None:
            hit = memo[key] = tuple(m for m in by_family.get(key[:2], ()) if _covers(m, r))
        out.append(hit)
    return out


def _maps_overlap(a: RevisionMap, b: RevisionMap) -> bool:
    return (a.vendor, a.family) == (b.vendor, b.family) and any(
        patterns_overlap(x, y) and not a.excludes(y) and not b.excludes(x)
        for x in a.part_numbers
        for y in b.part_numbers
    )


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def _data_dir_env() -> str | None:
    """$MCU_ERRATA_MCP_DATA_DIR, else the old $ERRATA_GUARD_DATA_DIR."""
    return os.environ.get(DATA_DIR_ENV) or os.environ.get(LEGACY_DATA_DIR_ENV) or None


def default_data_dir() -> Path:
    """Data directory: $MCU_ERRATA_MCP_DATA_DIR, else the packaged/checked-out data/."""
    env = _data_dir_env()
    if env:
        return Path(env)
    return package_dir("mcu_errata_mcp._data")


def is_bundled_data(data_dir: str | Path | None = None) -> bool:
    """True when ``data_dir`` resolves to the data shipped with the package
    (no directory given and no $MCU_ERRATA_MCP_DATA_DIR)."""
    if data_dir is not None or _data_dir_env():
        return False
    return True


def load_dataset(data_dir: str | Path | None = None, *, with_boards: bool = True) -> ErrataDataset:
    """Load, validate and index every YAML file under ``data_dir``.

    Raises DataValidationError listing every problem found (schema errors and
    cross-file rules) so a contributor sees them all at once. ``with_boards``
    False leaves boards.yaml unread (for the script that writes it).
    """
    return _load(data_dir, check_schema=True, with_boards=with_boards)


def load_bundled_or(data_dir: str | Path | None = None) -> ErrataDataset:
    """Server start-up load: like ``load_dataset``, but the bundled ``data/``
    skips the JSON Schema step, the per-file rules (folder names, dates,
    handled_by, register reads, revision maps) and the cross-file rules
    (duplicate ids, revisions each record names, overlapping revision maps,
    ...), which take most of the load time.

    CI checks the bundled data against the schema and the cross-file rules on
    every change (the "Validate" job runs ``mcu-errata-mcp-validate``, which
    calls ``load_dataset``). A data directory of your own (argument or
    $MCU_ERRATA_MCP_DATA_DIR) is checked in full.
    """
    bundled = is_bundled_data(data_dir)
    return _load(data_dir, check_schema=not bundled, check_rules=not bundled)


def _load(
    data_dir: str | Path | None,
    *,
    check_schema: bool,
    with_boards: bool = True,
    check_rules: bool = True,
) -> ErrataDataset:
    root = Path(data_dir) if data_dir is not None else default_data_dir()
    problems: list[ValidationProblem] = []
    located: list[_Located] = []
    maps: list[RevisionMap] = []

    for file, raw, doc in _index.documents(root):
        if doc is None:
            try:
                doc = yaml.load(raw.decode("utf-8"), Loader=_DataLoader)
            except yaml.YAMLError as exc:
                problems.append(ValidationProblem(file, "", f"YAML parse error: {exc}"))
                continue
        file_problems = validate_document(doc, file) if check_schema else []
        if file_problems:
            problems.extend(file_problems)
            continue
        vendor_dir, family_dir = file.parent.parent.name, file.parent.name
        if doc["kind"] == "revision_map":
            m = _revision_map_from_doc(doc)
            maps.append(m)
            if not check_rules:
                continue
            problems.extend(_check_location(file, "", m.vendor, m.family, vendor_dir, family_dir))
            problems.extend(_check_date_version(file, "/source/date", m.source, doc))
            problems.extend(_check_register_read(file, m, doc))
            problems.extend(_check_revision_bits(file, m, doc))
            if m.id_value_source is not None:
                if str(doc["schema_version"]) != "0.4":
                    problems.append(ValidationProblem(file, "/id_value_source", "needs schema_version '0.4' in this file"))
                problems.extend(_check_date_version(file, "/id_value_source/date", m.id_value_source, doc))
            if m.read_source is not None:
                if str(doc["schema_version"]) != "0.4":
                    problems.append(ValidationProblem(file, "/read_source", "needs schema_version '0.4' in this file"))
                problems.extend(_check_date_version(file, "/read_source/date", m.read_source, doc))
            problems.extend(_check_revision_map(file, m))
        elif not check_rules:
            for i, raw in enumerate(doc["records"]):
                located.append(_Located(_record_from_doc(raw), file, f"/records/{i}"))
        else:
            for i, raw in enumerate(doc["records"]):
                r = _record_from_doc(raw)
                problems.extend(
                    _check_location(file, f"/records/{i}", r.vendor, r.family, vendor_dir, family_dir)
                )
                if r.reference_only and str(doc["schema_version"]) not in ("0.3", "0.4"):
                    problems.append(
                        ValidationProblem(
                            file, f"/records/{i}/reference_only", "needs schema_version '0.3' or later in this file"
                        )
                    )
                problems.extend(_check_date_version(file, f"/records/{i}/source/date", r.source, doc))
                problems.extend(_check_handled_by(file, f"/records/{i}/workaround/handled_by", r))
                located.append(_Located(r, file, f"/records/{i}"))

    if check_rules:
        problems.extend(_stray_files(root))
    boards, board_problems = (
        load_boards(root, check_schema=check_schema, loader=_DataLoader) if with_boards else ((), [])
    )
    problems.extend(board_problems)

    if check_rules:
        problems.extend(_check_cross_file(located, maps))
    if problems:
        raise DataValidationError(problems)
    dataset = ErrataDataset((x.record for x in located), maps, boards)
    if check_schema:
        problems.extend(_check_board_chips(root, dataset))
        if problems:
            raise DataValidationError(problems)
    return dataset


def _check_board_chips(root: Path, dataset: ErrataDataset) -> list[ValidationProblem]:
    """Every board's chip names exactly one chip group of the data."""
    from .resolve import resolve_chip  # resolve imports this module

    out = []
    for i, b in enumerate(dataset.boards):
        try:
            resolve_chip(dataset, b.chip, boards=False)
        except McuErrataMcpError as exc:
            out.append(ValidationProblem(root / BOARDS_FILE, f"/boards/{i}/chip", f"{b.chip!r}: {exc}"))
    return out


def _stray_files(root: Path) -> list[ValidationProblem]:
    """.yml files anywhere, and .yaml files not at <vendor>/<family>/<file>.yaml.

    One walk over the tree with os.walk: building a Path for every file, as
    two rglob calls did, took a noticeable share of the start-up time.
    """
    yml: list[Path] = []
    misplaced: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        depth = len(Path(dirpath).relative_to(root).parts)
        for name in filenames:
            if name.endswith(".yml"):
                yml.append(Path(dirpath, name))
            elif name.endswith(".yaml") and depth != 2 and not (depth == 0 and name == BOARDS_FILE):
                misplaced.append(Path(dirpath, name))
    out = [ValidationProblem(p, "", "use the .yaml extension") for p in sorted(yml)]
    out += [
        ValidationProblem(p, "", "data files must sit at <vendor>/<family>/<file>.yaml")
        for p in sorted(misplaced)
    ]
    return out


# The YAML loader lives in index.py, which the package build also runs.
_DataLoader = _index.DataLoader


@dataclass(frozen=True, slots=True)
class _Located:
    """A record and where it was read from, for error messages."""

    record: ErrataRecord
    file: Path
    loc: str


def _check_location(
    file: Path, loc: str, vendor: str, family: str, vendor_dir: str, family_dir: str
) -> list[ValidationProblem]:
    out = []
    if vendor != vendor_dir:
        out.append(ValidationProblem(file, f"{loc}/vendor", f"is {vendor!r} but file is under {vendor_dir!r}"))
    if family != family_dir:
        out.append(ValidationProblem(file, f"{loc}/family", f"is {family!r} but file is under {family_dir!r}"))
    return out


# Branch names a source_url must not point at: the code there can change.
_MOVING_REFS = {"main", "master", "develop", "dev", "head", "latest"}


def _check_handled_by(file: Path, loc: str, r: ErrataRecord) -> list[ValidationProblem]:
    """A handled_by source_url (P26) points at a fixed release or commit, not a branch."""
    out = []
    for j, h in enumerate(r.workaround.handled_by):
        if h.source_url is None:
            continue
        ref = h.source_url.split("/blob/", 1)[1].split("/", 1)[0]
        if ref.lower() in _MOVING_REFS:
            out.append(
                ValidationProblem(file, f"{loc}/{j}/source_url", f"points at branch {ref!r}; use a tag or commit")
            )
    return out


def _check_register_read(file: Path, m: RevisionMap, doc: dict[str, Any]) -> list[ValidationProblem]:
    """id_source.read (P25) needs schema 0.4, a document of the map, and a field that fits."""
    read = m.id_source.read
    if read is None:
        return []
    out = []
    loc = "/id_source/read"
    if str(doc["schema_version"]) != "0.4":
        out.append(ValidationProblem(file, loc, "needs schema_version '0.4' in this file"))
    docs = {m.source.document_id}
    if m.id_value_source is not None:
        docs.add(m.id_value_source.document_id)
    if m.read_source is not None:
        docs.add(m.read_source.document_id)
    if read.document_id not in docs:
        out.append(
            ValidationProblem(
                file,
                f"{loc}/document_id",
                f"{read.document_id!r} is neither source, id_value_source nor read_source of this map",
            )
        )
    if read.lsb + read.bits > read.width:
        out.append(ValidationProblem(file, loc, f"bits {read.lsb}+{read.bits} do not fit a {read.width}-bit read"))
    if read.address % (read.width // 8):
        out.append(ValidationProblem(file, f"{loc}/address", f"is not aligned for a {read.width}-bit read"))
    if "id_source.read" in m.unverified_fields or "id_source" in m.unverified_fields:
        out.append(ValidationProblem(file, loc, "a read must be confirmed from its document; leave it out instead"))
    return out


def _check_revision_bits(file: Path, m: RevisionMap, doc: dict[str, Any]) -> list[ValidationProblem]:
    """id_source.read_bits (P30): schema 0.4, documents of the map, patterns that fit."""
    rb = m.id_source.read_bits
    if rb is None:
        return []
    out = []
    loc = "/id_source/read_bits"
    if str(doc["schema_version"]) != "0.4":
        out.append(ValidationProblem(file, loc, "needs schema_version '0.4' in this file"))
    if m.id_source.read is not None:
        out.append(ValidationProblem(file, loc, "a map has read or read_bits, not both"))
    docs = {m.source.document_id}
    if m.id_value_source is not None:
        docs.add(m.id_value_source.document_id)
    if m.read_source is not None:
        docs.add(m.read_source.document_id)
    if rb.document_id not in docs:
        out.append(
            ValidationProblem(
                file,
                f"{loc}/document_id",
                f"{rb.document_id!r} is neither source, id_value_source nor read_source of this map",
            )
        )
    names = {n for r in m.revisions for n in r.names()}
    patterns: dict[str, str] = {}
    for name, pattern in rb.values:
        if name not in names:
            out.append(ValidationProblem(file, f"{loc}/values/{name}", "is not a revision of this map"))
        if len(pattern) != len(rb.bits):
            out.append(ValidationProblem(file, f"{loc}/values/{name}", f"has {len(pattern)} bits, bits lists {len(rb.bits)}"))
        if pattern in patterns:
            out.append(ValidationProblem(file, f"{loc}/values/{name}", f"reads the same bits as {patterns[pattern]!r}"))
        patterns.setdefault(pattern, name)
    addr: dict[str, int] = {}
    for i, b in enumerate(rb.bits):
        if b.address % 4:
            out.append(ValidationProblem(file, f"{loc}/bits/{i}/address", "is not aligned for a 32-bit read"))
        if addr.setdefault(b.register, b.address) != b.address:
            out.append(ValidationProblem(file, f"{loc}/bits/{i}/address", f"differs from the other bits of {b.register}"))
    known = dict(rb.values)
    for i, e in enumerate(rb.exceptions):
        eloc = f"{loc}/exceptions/{i}"
        if e.revision not in known:
            out.append(ValidationProblem(file, f"{eloc}/revision", "has no pattern in values"))
        if e.document_id not in docs:
            out.append(
                ValidationProblem(
                    file,
                    f"{eloc}/document_id",
                    f"{e.document_id!r} is neither source, id_value_source nor read_source of this map",
                )
            )
        for j, c in enumerate(e.when):
            if c.lsb + c.bits > 32:
                out.append(ValidationProblem(file, f"{eloc}/when/{j}", f"bits {c.lsb}+{c.bits} do not fit a 32-bit read"))
            if c.value >= 1 << c.bits:
                out.append(ValidationProblem(file, f"{eloc}/when/{j}/value", f"does not fit {c.bits} bits"))
            if c.address % 4:
                out.append(ValidationProblem(file, f"{eloc}/when/{j}/address", "is not aligned for a 32-bit read"))
            if addr.setdefault(c.register, c.address) != c.address:
                out.append(ValidationProblem(file, f"{eloc}/when/{j}/address", f"differs from the other uses of {c.register}"))
    if len({(b.address, b.bit) for b in rb.bits}) != len(rb.bits):
        out.append(ValidationProblem(file, f"{loc}/bits", "lists a bit twice"))
    if "id_source.read_bits" in m.unverified_fields or "id_source" in m.unverified_fields:
        out.append(ValidationProblem(file, loc, "a read must be confirmed from its document; leave it out instead"))
    return out


def _check_revision_map(file: Path, m: RevisionMap) -> list[ValidationProblem]:
    out = []
    seen: dict[str, str] = {}
    values: dict[str, str] = {}
    for i, rev in enumerate(m.revisions):
        for n in rev.names():
            key = n.upper()
            if key in seen:
                out.append(ValidationProblem(file, f"/revisions/{i}", f"name {n!r} already used by revision {seen[key]!r}"))
            seen[key] = rev.name
        if rev.id_value is None and rev.other_id_values:
            out.append(ValidationProblem(file, f"/revisions/{i}/other_id_values", "needs an id_value"))
        for j, value in enumerate(rev.id_values()):
            loc = f"/revisions/{i}/id_value" if j == 0 else f"/revisions/{i}/other_id_values/{j - 1}"
            if m.id_encoding is IdEncoding.MAJOR_MINOR_MXX and not _VERSION_RE.match(
                value.strip().lower()
            ):
                out.append(ValidationProblem(file, loc, "must be a version such as 'v3.1' when id_encoding is major_minor_mxx"))
                continue
            if m.id_encoding is IdEncoding.BUILD_CODE_LETTER and not re.fullmatch(
                r"[A-Z]", value.strip()
            ):
                out.append(ValidationProblem(file, loc, "must be one upper-case letter (the build code's hardware version) when id_encoding is build_code_letter"))
                continue
            v = normalize_id_value(value, m.id_encoding)
            # A raw register value may be shared: ES0182 Table 2 gives revisions
            # Y and 4 one REV_ID. So may a build-code letter (P19): nRF9160
            # revisions 1 and 2 are build codes B0A and B1A. A version (vM.X)
            # names exactly one revision, and no revision lists a value twice.
            if v in values and (
                m.id_encoding is IdEncoding.MAJOR_MINOR_MXX or values[v] == rev.name
            ):
                out.append(ValidationProblem(file, loc, f"same value as revision {values[v]!r}"))
            values.setdefault(v, rev.name)
    if any(rev.id_value is None for rev in m.revisions) and "revisions" not in m.unverified_fields:
        out.append(ValidationProblem(file, "/unverified_fields", "a revision has id_value null; list 'revisions' as unverified"))
    for i, prefix in enumerate(m.excluded_part_prefixes):
        loc = f"/excluded_part_prefixes/{i}"
        if any(p.upper().startswith(prefix.upper()) for p in m.part_numbers):
            out.append(ValidationProblem(file, loc, f"{prefix!r} would exclude this map's own part numbers"))
        elif not any(part_matches(prefix, p) for p in m.part_numbers):
            out.append(ValidationProblem(file, loc, f"{prefix!r} never matches {list(m.part_numbers)}; it excludes nothing"))
    if "excluded_part_prefixes" in m.unverified_fields and not m.excluded_part_prefixes:
        out.append(ValidationProblem(file, "/unverified_fields", "lists excluded_part_prefixes but there are none"))
    if "source.archive_url" in m.unverified_fields and m.source.archive_url is None:
        out.append(ValidationProblem(file, "/unverified_fields", "lists source.archive_url but there is none"))
    return out


def _check_cross_file(located: list[_Located], maps: list[RevisionMap]) -> list[ValidationProblem]:
    out: list[ValidationProblem] = []

    # Revision maps of one family must not claim the same parts.
    family_maps: dict[tuple[str, str], list[RevisionMap]] = {}
    for m in maps:
        family_maps.setdefault((m.vendor, m.family), []).append(m)
    pairs = [(a, b) for group in family_maps.values() for i, a in enumerate(group) for b in group[i + 1 :]]
    for a, b in pairs:
        if _maps_overlap(a, b):
            out.append(
                ValidationProblem(
                    Path(f"data/{a.vendor}/{a.family}"),
                    "",
                    f"revision maps for {list(a.part_numbers)} and {list(b.part_numbers)} overlap; list the narrower parts in excluded_part_prefixes of the wider map",
                )
            )

    vocab = peripheral_vocabulary()
    seen_ids: dict[str, Path] = {}
    coverage = _covering_maps(maps, (x.record for x in located))
    for x, covering in zip(located, coverage):
        r, file, loc = x.record, x.file, x.loc
        if r.id in seen_ids:
            out.append(ValidationProblem(file, f"{loc}/id", f"duplicate id, also in {seen_ids[r.id]}"))
        seen_ids[r.id] = file

        prefix = f"{r.vendor}-{r.family}-"
        if not r.id.startswith(prefix):
            out.append(ValidationProblem(file, f"{loc}/id", f"must start with {prefix!r}"))

        if not vocab.is_canonical(r.peripheral):
            canon = vocab.canonical(r.peripheral)
            if canon is not None:
                msg = f"{r.peripheral!r} is a synonym; use the canonical name {canon!r}"
            else:
                msg = f"{r.peripheral!r} is not in schema/peripherals.yaml; use a listed name or add it there"
            out.append(ValidationProblem(file, f"{loc}/peripheral", msg))

        for rev_name in r.partially_affected_revisions:
            if rev_name not in r.affected_silicon_revisions:
                out.append(ValidationProblem(file, f"{loc}/partially_affected_revisions", f"{rev_name!r} must also be in affected_silicon_revisions"))

        if not covering:
            out.append(ValidationProblem(file, f"{loc}/part_numbers", "no revision map covers these parts"))
            continue
        # A record whose parts fall under several revision maps names the
        # revisions of all of them: ES0291 gives STM32F070x6 revisions A, 1
        # and STM32F070xB revisions Y, 1, 2, so one STM32F070 erratum lists A,
        # 1, Y and 2. Each name must then be a revision of at least one of those
        # maps; with one map, of that map.
        canonical = {rev.name for m in covering for rev in m.revisions}
        names = {n.upper(): rev.name for m in covering for rev in m.revisions for n in rev.names()}
        where = list(covering[0].part_numbers) if len(covering) == 1 else [
            p for m in covering for p in m.part_numbers
        ]
        for rev_name in r.affected_silicon_revisions:
            if rev_name not in canonical:
                hint = f" (use {names[rev_name.upper()]!r})" if rev_name.upper() in names else ""
                out.append(ValidationProblem(file, f"{loc}/affected_silicon_revisions", f"revision {rev_name!r} not defined for {where}{hint}"))
        if r.fixed_in_revision is not None:
            if r.fixed_in_revision not in canonical:
                out.append(ValidationProblem(file, f"{loc}/fixed_in_revision", f"revision {r.fixed_in_revision!r} not defined for {where}"))
            if r.fixed_in_revision in r.affected_silicon_revisions:
                out.append(ValidationProblem(file, f"{loc}/fixed_in_revision", "is also listed as affected"))

        if "source.page" in r.unverified_fields and r.source.page is None:
            out.append(ValidationProblem(file, f"{loc}/unverified_fields", "lists source.page but there is no page"))
        if "vendor_ref" in r.unverified_fields and r.vendor_ref is None:
            out.append(ValidationProblem(file, f"{loc}/unverified_fields", "lists vendor_ref but there is no vendor_ref"))
        if r.date_code is not None:
            dc = r.date_code
            if (dc.before is None) == (dc.through is None):
                out.append(ValidationProblem(file, f"{loc}/date_code", "needs exactly one of before and through"))
            if dc.start is not None and dc.through is None:
                out.append(ValidationProblem(file, f"{loc}/date_code", "from needs through (a closed range)"))
        for name, present in (
            ("impact", r.impact is not None),
            ("partially_affected_revisions", bool(r.partially_affected_revisions)),
            ("source.archive_url", r.source.archive_url is not None),
        ):
            if name in r.unverified_fields and not present:
                out.append(ValidationProblem(file, f"{loc}/unverified_fields", f"lists {name} but there is no {name}"))
    return out


def _check_date_version(file: Path, loc: str, source: SourceRef, doc: dict[str, Any]) -> list[ValidationProblem]:
    """A month-only date or no date (v0.4) needs schema_version 0.4 in the file."""
    if source.date_precision != "day" and str(doc["schema_version"]) != "0.4":
        return [ValidationProblem(file, loc, "a month-only date or no date needs schema_version '0.4' in this file")]
    return []


def _source_from_doc(d: dict[str, Any]) -> SourceRef:
    return SourceRef(
        document_id=d["document_id"],
        document_revision=str(d["document_revision"]),
        date=None if d["date"] is None else str(d["date"]),
        url=d["url"],
        section=str(d["section"]),
        title=d.get("title"),
        page=d.get("page"),
        archive_url=d.get("archive_url"),
        document_aliases=tuple(d.get("document_aliases") or ()),
    )


# Fixed text for reference-only records (schema v0.3). It is ours and says only
# that the source has to be read; nothing in it comes from the vendor document.
REFERENCE_ONLY_TITLE = "{ref}: reference only, read the source document"
REFERENCE_ONLY_DESCRIPTION = (
    "Reference-only record: mcu-errata-mcp keeps this erratum's identifier, affected "
    "revisions and a link, but no summary or workaround, because the document's terms "
    "do not allow one. Read the cited section of the source document."
)


def _reference_record_from_doc(d: dict[str, Any]) -> ErrataRecord:
    return ErrataRecord(
        id=d["id"],
        vendor=d["vendor"],
        family=d["family"],
        part_numbers=tuple(d["part_numbers"]),
        affected_silicon_revisions=tuple(d["affected_silicon_revisions"]),
        fixed_in_revision=d["fixed_in_revision"],
        peripheral=d["peripheral"],
        title=REFERENCE_ONLY_TITLE.format(ref=d["vendor_ref"]),
        description_summary=REFERENCE_ONLY_DESCRIPTION,
        trigger_conditions=(),
        workaround=Workaround(status=WorkaroundStatus.NOT_SUMMARIZED),
        detectability=Detectability.DOCUMENTATION_ONLY,
        source=_source_from_doc(d["source"]),
        vendor_ref=d["vendor_ref"],
        unverified_fields=tuple(d.get("unverified_fields", ())),
        tags=tuple(d.get("tags", ())),
        reference_only=True,
    )


def _record_from_doc(d: dict[str, Any]) -> ErrataRecord:
    if d.get("reference_only"):
        return _reference_record_from_doc(d)
    w = d["workaround"]
    return ErrataRecord(
        id=d["id"],
        vendor=d["vendor"],
        family=d["family"],
        part_numbers=tuple(d["part_numbers"]),
        affected_silicon_revisions=tuple(d["affected_silicon_revisions"]),
        fixed_in_revision=d["fixed_in_revision"],
        peripheral=d["peripheral"],
        title=d["title"],
        description_summary=d["description_summary"],
        trigger_conditions=tuple(d["trigger_conditions"]),
        workaround=Workaround(
            status=WorkaroundStatus(w["status"]),
            summary=w.get("summary"),
            steps=tuple(w.get("steps", ())),
            handled_by=tuple(
                HandledBy(
                    component=h["component"],
                    since=h.get("since"),
                    note=h.get("note"),
                    symbol_or_file=h.get("symbol_or_file"),
                    source_url=h.get("source_url"),
                )
                for h in w.get("handled_by", ())
            ),
        ),
        detectability=Detectability(d["detectability"]),
        source=_source_from_doc(d["source"]),
        vendor_ref=d.get("vendor_ref"),
        unverified_fields=tuple(d.get("unverified_fields", ())),
        tags=tuple(d.get("tags", ())),
        partially_affected_revisions=tuple(d.get("partially_affected_revisions", ())),
        partially_affected_note=d.get("partially_affected_note"),
        impact=Impact(d["impact"]) if "impact" in d else None,
        date_code=_date_code_from_doc(d["date_code"]) if "date_code" in d else None,
    )


def _date_code_from_doc(d: dict[str, Any]) -> DateCode:
    return DateCode(
        format=d["format"],
        before=d.get("before"),
        through=d.get("through"),
        start=d.get("from"),
        also=tuple(d.get("also", ())),
        note=d.get("note"),
    )


def _register_read_from_doc(d: dict[str, Any]) -> RegisterRead:
    return RegisterRead(
        address=int(d["address"], 16),
        width=int(d["width"]),
        lsb=int(d["lsb"]),
        bits=int(d["bits"]),
        document_id=str(d["document_id"]),
        section=str(d["section"]),
    )


def _revision_bits_from_doc(d: dict[str, Any]) -> RevisionBits:
    return RevisionBits(
        bits=tuple(
            RevisionBit(register=str(b["register"]), address=int(b["address"], 16), bit=int(b["bit"]))
            for b in d["bits"]
        ),
        values=tuple((str(k), str(v)) for k, v in d["values"].items()),
        document_id=str(d["document_id"]),
        section=str(d["section"]),
        bits_section=str(d["bits_section"]),
        exceptions=tuple(
            RevisionException(
                revision=str(e["revision"]),
                when=tuple(
                    FieldCondition(
                        register=str(c["register"]),
                        address=int(c["address"], 16),
                        lsb=int(c["lsb"]),
                        bits=int(c["bits"]),
                        value=int(c["value"]),
                    )
                    for c in e["when"]
                ),
                document_id=str(e["document_id"]),
                section=str(e["section"]),
            )
            for e in d.get("exceptions", ())
        ),
    )


def _revision_map_from_doc(d: dict[str, Any]) -> RevisionMap:
    ids = d["id_source"]
    return RevisionMap(
        vendor=d["vendor"],
        family=d["family"],
        part_numbers=tuple(d["part_numbers"]),
        id_source=IdSource(
            location=ids["location"],
            field=ids["field"],
            notes=ids.get("notes"),
            read=_register_read_from_doc(ids["read"]) if "read" in ids else None,
            read_bits=_revision_bits_from_doc(ids["read_bits"]) if "read_bits" in ids else None,
        ),
        revisions=tuple(
            SiliconRevision(
                name=r["name"],
                id_value=r["id_value"],
                aliases=tuple(r.get("aliases", ())),
                notes=r.get("notes"),
                other_id_values=tuple(r.get("other_id_values", ())),
                core_revisions=tuple(sorted((r.get("core_revisions") or {}).items())),
            )
            for r in d["revisions"]
        ),
        source=_source_from_doc(d["source"]),
        device_id=d.get("device_id"),
        unverified_fields=tuple(d.get("unverified_fields", ())),
        excluded_part_prefixes=tuple(d.get("excluded_part_prefixes", ())),
        id_encoding=IdEncoding(d.get("id_encoding", "raw")),
        id_value_source=_source_from_doc(d["id_value_source"]) if d.get("id_value_source") else None,
        read_source=_source_from_doc(d["read_source"]) if d.get("read_source") else None,
        cores=tuple(d.get("cores") or ()),
    )
