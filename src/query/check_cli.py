"""mcu-errata-mcp-check: list the errata a firmware project should check, for CI.

    mcu-errata-mcp-check [PATH] [--format text|markdown|github] [--fail-on never|errata]

Reads the project with ``check_project`` (the chip and the peripherals its
project files turn on) and prints, for each target, every erratum of those
peripherals with its detectability, workaround status and source. With
``--format github`` it also prints one notice annotation per project file
and writes the markdown to ``$GITHUB_STEP_SUMMARY`` when that is set.
``--fail-on errata`` exits with 1 when any erratum is listed. Read-only, like
check_project.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from mcu_errata_mcp.core import ErrataDataset
from mcu_errata_mcp.core.loader import load_bundled_or
from mcu_errata_mcp.core.resolve import record_applies_to_part, resolve_chip

from .project import check_project

MAX_PER_PERIPHERAL = 50


def _errata(ds: ErrataDataset, target: dict[str, Any]) -> list[tuple[str, list]]:
    if target.get("chip") is None or not target["chip_name"]:
        return []
    info = resolve_chip(ds, target["chip_name"])
    out = []
    for p in sorted(target["errata"]):
        records = [
            r for r in ds.records_for_chip(info, peripheral=p) if record_applies_to_part(r, target["chip_name"], info)
        ]
        out.append((p, records))
    return out


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def markdown(answer: dict[str, Any], ds: ErrataDataset) -> tuple[str, int]:
    """The report as markdown, and the number of errata listed."""
    lines = ["## Silicon errata to check (mcu-errata-mcp)", ""]
    if answer["status"] != "ok":
        lines += [answer["notes"][0], ""]
        return "\n".join(lines), 0
    total = 0
    for t in answer["targets"]:
        chip = t["chip_name"] or "chip unknown"
        board = f" (board {t['board']})" if t.get("board") else ""
        lines.append(f"### `{t['file']}`: {chip}{board}")
        lines.append("")
        groups = _errata(ds, t)
        if t.get("chip") is None:
            lines += [f"- {n}" for n in t.get("notes", [])] + [""]
            continue
        if not groups:
            lines += ["No erratum for the peripherals this project turns on.", ""]
            continue
        lines += ["| Peripheral | Erratum | Detectability | Workaround | Source |", "| --- | --- | --- | --- | --- |"]
        for p, records in groups:
            for r in records[:MAX_PER_PERIPHERAL]:
                lines.append(
                    f"| {p} | {_cell(r.title)} (`{r.id}`) | {r.detectability.value} | "
                    f"{r.workaround.status.value} | [{_cell(r.source.citation())}]({r.source.url}) |"
                )
            if len(records) > MAX_PER_PERIPHERAL:
                lines.append(f"| {p} | and {len(records) - MAX_PER_PERIPHERAL} more | | | |")
            total += len(records)
        lines.append("")
    lines.append(
        "Each workaround is in the cited document; an agent with the mcu-errata-mcp server gets it from "
        "`check_before_coding(chip, peripheral)`."
    )
    return "\n".join(lines), total


def _escape_annotation(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def annotations(answer: dict[str, Any], root: Path) -> list[str]:
    out = []
    for t in answer.get("targets", []):
        file = t["file"].split(" [", 1)[0]
        path = (root / file).as_posix()
        if t.get("chip") is None:
            msg = "; ".join(t.get("notes", [])) or "chip not found"
            out.append(f"::warning file={path},title=mcu-errata-mcp::{_escape_annotation(msg)}")
            continue
        n = sum(t["errata"].values())
        per = ", ".join(f"{p} {c}" for p, c in sorted(t["errata"].items())) or "none"
        out.append(
            f"::notice file={path},title=mcu-errata-mcp::"
            + _escape_annotation(f"{t['chip_name']}: {n} errata for the peripherals turned on ({per}).")
        )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mcu-errata-mcp-check", description=__doc__.split("\n", 1)[0])
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--format", choices=("text", "markdown", "github"), default="text")
    ap.add_argument("--fail-on", choices=("never", "errata"), default="never")
    args = ap.parse_args(argv)
    ds = load_bundled_or()
    answer = check_project(ds, args.path)
    report, total = markdown(answer, ds)
    if args.format == "github":
        for line in annotations(answer, Path(args.path)):
            print(line)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(report + "\n")
    print(report)
    if args.fail_on == "errata" and total:
        print(f"{total} errata listed (--fail-on errata).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
