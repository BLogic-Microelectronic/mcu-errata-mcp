"""The JSON report a freshness check writes with ``--report FILE``.

    {"vendor": "st", "checked_at": "2026-12-28T06:41:07Z",
     "documents": [{"document_id": "ES0182", "status": "differs", "problems": 2}, ...]}

``status`` is ``current``, ``differs`` (the vendor's document no longer matches
the data: a new revision, or errata added or removed) or ``error`` (it could
not be read). Only the document id, the status and the number of problems are
written, nothing read from the vendor's document, because the site publishes
the report in its Atom feeds (``site/build_site.py --freshness``).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


def status_of(result) -> str:
    if result.error:
        return "error"
    return "differs" if result.problems else "current"


def write_report(path: Path, vendor: str, results: Iterable, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    report = {
        "vendor": vendor,
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "documents": [
            {"document_id": r.document_id, "status": status_of(r), "problems": len(r.problems)}
            for r in sorted(results, key=lambda r: r.document_id)
        ],
    }
    Path(path).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
