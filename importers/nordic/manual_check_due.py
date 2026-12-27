#!/usr/bin/env python3
"""Say whether the monthly manual Nordic freshness check is due.

    uv run python importers/nordic/manual_check_due.py   # exit 1 when due

Reads reports/freshness/nordic-manual.yaml. The check is due when no check is
recorded or the newest one is more than MAX_DAYS old. It reads no web page.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
RECORD = REPO_ROOT / "reports" / "freshness" / "nordic-manual.yaml"
MAX_DAYS = 35  # a month plus the first week of the next
RESULTS = ("current", "differs")


def load(path: Path = RECORD) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    checks = doc.get("checks") or []
    for c in checks:
        if not isinstance(c.get("date"), dt.date) or c.get("result") not in RESULTS:
            raise ValueError(f"{path}: each check needs a date and a result in {RESULTS}: {c!r}")
        if not isinstance(c.get("documents"), int) or c["documents"] < 1:
            raise ValueError(f"{path}: each check needs the number of documents read: {c!r}")
    dates = [c["date"] for c in checks]
    if dates != sorted(dates, reverse=True):
        raise ValueError(f"{path}: checks must be newest first")
    return checks


def due(checks: list[dict], today: dt.date) -> tuple[bool, str]:
    if not checks:
        return True, "no manual Nordic check is recorded yet"
    last = checks[0]["date"]
    age = (today - last).days
    if age > MAX_DAYS:
        return True, f"the last manual Nordic check was on {last}, {age} days ago"
    return False, f"the last manual Nordic check was on {last} ({checks[0]['result']})"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", type=Path, default=RECORD)
    ap.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today())
    args = ap.parse_args(argv)
    is_due, message = due(load(args.record), args.today)
    print(("due: " if is_due else "not due: ") + message)
    return 1 if is_due else 0


if __name__ == "__main__":
    sys.exit(main())
