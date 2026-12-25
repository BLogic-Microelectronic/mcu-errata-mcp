#!/usr/bin/env python3
"""The pre-registered analysis (PREREGISTRATION.md, "Analysis"), for one or more runs.

    python evals/behaviour/preregistered/analyze.py evals/behaviour/preregistered/results/<run> [<run> ...] > analysis.md

Each run directory holds results.json (written by run.py) and run.json. For
each run (one model) it prints the pass rate with and without mcu-errata-mcp
over the answers that contain code, the difference, a 95 % interval from a
bootstrap over tasks (10,000 resamples, seed 20261225), the exact two-sided
sign test over tasks, and the same per vendor. Runs are never pooled.
"""

from __future__ import annotations

import json
import random
import sys
from math import comb
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
SEED = 20261225
RESAMPLES = 10_000


def _rate(rows: list[dict]) -> float | None:
    scored = [r for r in rows if r["passed"] is not None]
    return sum(r["passed"] for r in scored) / len(scored) if scored else None


def per_task(results: list[dict], tasks: list[str]) -> dict[str, tuple[float | None, float | None]]:
    out = {}
    for t in tasks:
        w = _rate([r for r in results if r["task"] == t and r["condition"] == "with"])
        wo = _rate([r for r in results if r["task"] == t and r["condition"] == "without"])
        out[t] = (w, wo)
    return out


def sign_test(diffs: list[float]) -> float:
    """Exact two-sided sign test p value over the non-zero task differences."""
    pos, neg = sum(d > 0 for d in diffs), sum(d < 0 for d in diffs)
    n = pos + neg
    if n == 0:
        return 1.0
    k = min(pos, neg)
    p = sum(comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * p)


def bootstrap(pairs: list[tuple[float, float]]) -> tuple[float, float]:
    rng = random.Random(SEED)
    stats = []
    for _ in range(RESAMPLES):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        stats.append(sum(w for w, _ in sample) / len(sample) - sum(o for _, o in sample) / len(sample))
    stats.sort()
    return stats[int(0.025 * RESAMPLES)], stats[int(0.975 * RESAMPLES) - 1]


def summary(results: list[dict], task_ids: list[str]) -> str:
    rates = per_task(results, task_ids)
    pairs = [(w, o) for w, o in rates.values() if w is not None and o is not None]
    if not pairs:
        return "no task has scored answers in both conditions"
    w = sum(p[0] for p in pairs) / len(pairs)
    o = sum(p[1] for p in pairs) / len(pairs)
    lo, hi = bootstrap(pairs)
    p = sign_test([a - b for a, b in pairs])
    return f"{len(pairs)} tasks · with {w:.1%} · without {o:.1%} · difference {w - o:+.1%} (95 % CI {lo:+.1%} to {hi:+.1%}) · sign test p = {p:.3f}"


def main(argv: list[str]) -> int:
    tasks = yaml.safe_load((HERE / "tasks.yaml").read_text())["tasks"]
    vendors = sorted({t["vendor"] for t in tasks})
    for run in map(Path, argv):
        meta = json.loads((run / "run.json").read_text()) if (run / "run.json").exists() else {}
        results = json.loads((run / "results.json").read_text())
        no_code = sum(r["passed"] is None for r in results)
        print(f"## {meta.get('model', run.name)}\n")
        print(f"- All tasks: {summary(results, [t['id'] for t in tasks])}")
        for v in vendors:
            print(f"- {v}: {summary(results, [t['id'] for t in tasks if t['vendor'] == v])}")
        print(f"- Answers without code (left out): {no_code} of {len(results)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
