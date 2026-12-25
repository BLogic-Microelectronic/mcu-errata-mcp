"""Development boards and the chip on each (data/boards.yaml).

A build file often names only the board (PlatformIO ``board = nucleo_f401re``,
Zephyr ``BOARD=nrf52840dk/nrf52840``). This module reads the board list that
importers/boards/build_boards.py writes from the boards' own definitions, so
``resolve_chip`` can take a board name for its chip.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from .errors import ValidationProblem
from .schema import schema_dir

BOARDS_FILE = "boards.yaml"
ECOSYSTEMS = ("zephyr", "platformio")

# Branch names a source_url must not point at: the file there can change.
_MOVING_REFS = {"main", "master", "develop", "dev", "head", "latest"}


@dataclass(frozen=True, slots=True)
class Board:
    """One board of one build system and the chip its definition names."""

    id: str
    ecosystem: str
    chip: str
    source_url: str
    name: str | None = None


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads((schema_dir() / "boards.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def board_title_key(name: str) -> str:
    """A board's full name for lookup: lower case, letters and digits only."""
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def board_names(query: str) -> list[str]:
    """Names to look a build-system board string up by, most specific first.

    Zephyr's ``nrf52dk/nrf52832/ns`` (board, SoC, variant) is looked up as
    ``nrf52dk/nrf52832``, then ``nrf52dk``. A board with several SoCs is
    listed only as board/soc, so the bare name does not pick one of them.
    """
    parts = [p for p in query.strip().lower().split("@", 1)[0].split("/") if p]
    if not parts:
        return []
    return [f"{parts[0]}/{parts[1]}", parts[0]] if len(parts) > 1 else [parts[0]]


def load_boards(root: Path, *, check_schema: bool, loader: Any) -> tuple[tuple[Board, ...], list[ValidationProblem]]:
    """The boards in ``root/boards.yaml`` (none when the file is missing) and any problems found."""
    path = root / BOARDS_FILE
    if not path.is_file():
        return (), []
    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
    except yaml.YAMLError as exc:
        return (), [ValidationProblem(path, "", f"YAML parse error: {exc}")]
    if check_schema:
        errors = sorted(_validator().iter_errors(doc), key=lambda e: list(e.absolute_path))
        if errors:
            return (), [
                ValidationProblem(path, "".join(f"/{p}" for p in e.absolute_path), e.message) for e in errors
            ]
    boards: list[Board] = []
    problems: list[ValidationProblem] = []
    seen: set[tuple[str, str]] = set()
    for i, raw in enumerate(doc["boards"]):
        b = Board(raw["id"], raw["ecosystem"], raw["chip"], raw["source_url"], raw.get("name"))
        key = (b.ecosystem, b.id.lower())
        if key in seen:
            problems.append(ValidationProblem(path, f"/boards/{i}/id", f"{b.id!r} is listed twice for {b.ecosystem}"))
        seen.add(key)
        ref = b.source_url.split("/blob/", 1)[1].split("/", 1)[0]
        if ref.lower() in _MOVING_REFS:
            problems.append(
                ValidationProblem(path, f"/boards/{i}/source_url", f"points at branch {ref!r}; use a tag or commit")
            )
        boards.append(b)
    return tuple(boards), problems
