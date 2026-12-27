"""mcu-errata-mcp-check: list the errata a firmware project should check, for CI.

    mcu-errata-mcp-check [PATH] [--format text|markdown|github] [--fail-on LEVEL] [--comment FILE]

Reads the project with ``check_project`` (the chip and the peripherals its
project files turn on) and prints, for each target, every erratum of those
peripherals with its detectability, workaround status and source. With
``--format github`` it also prints one notice annotation per project file
and writes the markdown to ``$GITHUB_STEP_SUMMARY`` when that is set.
``--comment FILE`` writes a short markdown with the high-impact errata, for a
pull request comment.

``--fail-on`` sets when the command exits with 1: ``never`` (the default; it
only warns, with one warning annotation per project file that has
high-impact errata), ``errata`` (any erratum listed), or an impact level,
which fails on any listed erratum of that impact or a more severe one, in
this order: hardware_damage, security, data_corruption, hang_or_reset,
functional, performance, cosmetic. Errata whose source states no impact
count only for ``errata``. Read-only, like check_project.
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

from .project import check_project, errata_for_peripheral

MAX_PER_PERIPHERAL = 50
MAX_IN_COMMENT = 30
COMMENT_MARKER = "<!-- mcu-errata-mcp check -->"

# Most severe first; --fail-on LEVEL fails on LEVEL and everything before it.
SEVERITY = (
    "hardware_damage",
    "security",
    "data_corruption",
    "hang_or_reset",
    "functional",
    "performance",
    "cosmetic",
)
HIGH_IMPACT = SEVERITY[:4]


def _at_or_above(level: str) -> set[str]:
    return set(SEVERITY[: SEVERITY.index(level) + 1])


def _errata(ds: ErrataDataset, target: dict[str, Any]) -> list[tuple[str, list]]:
    if target.get("chip") is None or not target["chip_name"]:
        return []
    info = resolve_chip(ds, target["chip_name"])
    out = []
    chip_records = ds.records_for_chip(info)
    for p in sorted(target["errata"]):
        records = [
            r for r in errata_for_peripheral(chip_records, p) if record_applies_to_part(r, target["chip_name"], info)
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


def listed(answer: dict[str, Any], ds: ErrataDataset) -> list[tuple[dict[str, Any], str, list]]:
    """(target, peripheral, records) for every target whose chip is known."""
    out = []
    for t in answer.get("targets", []) if answer["status"] == "ok" else []:
        for p, records in _errata(ds, t):
            out.append((t, p, records))
    return out


def comment(answer: dict[str, Any], ds: ErrataDataset) -> str:
    """Pull request comment: the high-impact errata of each target, most severe first."""
    lines = [COMMENT_MARKER, "### Silicon errata to check (mcu-errata-mcp)", ""]
    if answer["status"] != "ok":
        return "\n".join(lines + [answer["notes"][0]])
    by_target: dict[str, list] = {}
    totals: dict[str, int] = {}
    unstated: dict[str, int] = {}
    for t, p, records in listed(answer, ds):
        key = f"`{t['file']}`: {t['chip_name']}"
        totals[key] = totals.get(key, 0) + len(records)
        unstated[key] = unstated.get(key, 0) + sum(1 for r in records if r.impact is None)
        by_target.setdefault(key, [])
        by_target[key] += [(p, r) for r in records if r.impact is not None and r.impact.value in HIGH_IMPACT]
    for t in answer["targets"]:
        if t.get("chip") is None:
            lines.append(f"- `{t['file']}`: chip not found. " + " ".join(t.get("notes", [])))
    for key, items in by_target.items():
        items.sort(key=lambda pr: (SEVERITY.index(pr[1].impact.value), pr[0], pr[1].id))
        # The documents leave the effect of many errata unstated: an erratum with no
        # impact is not known to be harmless, so say how many there are.
        blank = unstated[key]
        unstated_text = (
            f" {blank} of them {'has' if blank == 1 else 'have'} no impact stated in "
            f"{'its' if blank == 1 else 'their'} source document; read "
            f"{'it' if blank == 1 else 'them'} too."
            if blank
            else ""
        )
        if not items:
            if blank:
                lines += [
                    f"**{key}**: {totals[key]} errata for the peripherals turned on; none is "
                    f"stated to be high-impact.{unstated_text}",
                    "",
                ]
            else:
                lines += [f"**{key}**: none of its {totals[key]} errata for the peripherals turned on is high-impact.", ""]
            continue
        lines += [f"**{key}**: {len(items)} high-impact of {totals[key]} errata for the peripherals turned on.{unstated_text}", ""]
        for p, r in items[:MAX_IN_COMMENT]:
            lines.append(
                f"- **{r.impact.value}** · {p}: {_cell(r.title)} (`{r.id}`, "
                f"[{_cell(r.source.citation())}]({r.source.url}))"
            )
        if len(items) > MAX_IN_COMMENT:
            lines.append(f"- and {len(items) - MAX_IN_COMMENT} more in the job summary.")
        lines.append("")
    lines += [
        "The full table is in the job summary. Workarounds are in the cited documents, or from "
        "`check_before_coding(chip, peripheral)` with the mcu-errata-mcp server.",
    ]
    return "\n".join(lines)


def failing(answer: dict[str, Any], ds: ErrataDataset, fail_on: str) -> int:
    """How many listed errata make --fail-on fail."""
    if fail_on == "never":
        return 0
    groups = listed(answer, ds)
    if fail_on == "errata":
        return sum(len(records) for _, _, records in groups)
    levels = _at_or_above(fail_on)
    return sum(1 for _, _, records in groups for r in records if r.impact is not None and r.impact.value in levels)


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
        high = t.get("high_impact") or []
        if high:
            more = " (and more)" if any("high-impact errata; the first" in x for x in t.get("notes", [])) else ""
            out.append(
                f"::warning file={path},title=mcu-errata-mcp high-impact errata::"
                + _escape_annotation(f"{t['chip_name']}: {', '.join(high)}{more}.")
            )
        out.append(
            f"::notice file={path},title=mcu-errata-mcp::"
            + _escape_annotation(f"{t['chip_name']}: {n} errata for the peripherals turned on ({per}).")
        )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mcu-errata-mcp-check", description=__doc__.split("\n", 1)[0])
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--format", choices=("text", "markdown", "github"), default="text")
    ap.add_argument("--fail-on", choices=("never", "errata", *SEVERITY), default="never")
    ap.add_argument("--comment", metavar="FILE", help="write the pull request comment to FILE")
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
    if args.comment:
        Path(args.comment).write_text(comment(answer, ds) + "\n", encoding="utf-8")
    bad = failing(answer, ds, args.fail_on)
    if bad:
        print(f"{bad} errata at or above --fail-on {args.fail_on}.", file=sys.stderr)
        return 1
    if args.fail_on in SEVERITY:
        blank = sum(1 for _, _, records in listed(answer, ds) for r in records if r.impact is None)
        if blank:
            print(
                f"{blank} listed errata have no impact stated in their source document; "
                f"--fail-on {args.fail_on} does not count them. Read them in the report.",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
