#!/usr/bin/env python3
"""Run the pre-registered behaviour eval (PREREGISTRATION.md) for one model.

    uv run python evals/behaviour/preregistered/run.py --model "family/model-id" --out evals/behaviour/preregistered/results/<date>-<model> \\
        [--cmd-with "agent --mcp {mcp_config}" --cmd-without "agent"] [--trials 5]

It reuses tests/query/eval/run_eval.py (the same prompt line, the empty
working directory, web tools off for the Claude Code CLI) with this study's
tasks and checks, and writes ``run.json`` (study version, commit, model label,
trials) next to the answers before the first agent call. ``--score-only``
scores answers already saved under ``<out>/answers``. ``--resume`` keeps the
answers already saved (and the first run.json) and calls the agent only for
the missing ones, for a run that stopped on a failed call or a quota limit.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "tests" / "query" / "eval"))

import importlib.util  # noqa: E402

import run_eval  # noqa: E402

_spec = importlib.util.spec_from_file_location("behaviour_checks", HERE / "checks.py")
behaviour_checks = importlib.util.module_from_spec(_spec)
sys.modules["behaviour_checks"] = behaviour_checks
_spec.loader.exec_module(behaviour_checks)

TASKS = HERE / "tasks.yaml"


def load_tasks(path: Path = TASKS) -> list[run_eval.Task]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    fields = ("id", "chip", "silicon_revision", "errata_id", "check", "prompt")
    tasks = [run_eval.Task(**{k: t[k] for k in fields}) for t in doc["tasks"]]
    for t in tasks:
        if t.check not in behaviour_checks.CHECKS:
            raise ValueError(f"task {t.id}: unknown check {t.check!r}")
    return tasks


def _commit() -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--model", required=True, help="model family and id, as recorded in run.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--cmd-with")
    ap.add_argument("--cmd-without")
    ap.add_argument("--task", action="append")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--score-only", action="store_true")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args(argv)
    if args.trials < 5 and not args.score_only:
        ap.error("the pre-registration asks for at least 5 trials")

    run_eval.CHECKS = behaviour_checks.CHECKS
    run_eval.check_answer = behaviour_checks.check_answer
    run_eval.load_tasks = load_tasks

    args.out.mkdir(parents=True, exist_ok=True)
    run_json = args.out / "run.json"
    if args.resume and run_json.exists():
        recorded = json.loads(run_json.read_text(encoding="utf-8"))
        same = (recorded.get("model"), recorded.get("trials")) == (args.model, args.trials)
        if not same:
            ap.error(f"--resume: {run_json} records another model or trial count")
    elif not args.score_only:
        meta = {
            "study": "evals/behaviour/preregistered",
            "tasks_version": yaml.safe_load(TASKS.read_text())["version"],
            "commit": _commit(),
            "model": args.model,
            "trials": args.trials,
            "agent_with": args.cmd_with or "claude CLI (run_eval.claude_command)",
            "agent_without": args.cmd_without or "claude CLI (run_eval.claude_command)",
            "started": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        run_json.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    forward = ["--out", str(args.out), "--runs", str(args.trials), "--timeout", str(args.timeout)]
    if args.score_only:
        forward.append("--score-only")
    if args.resume:
        forward.append("--resume")
    if args.cmd_with:
        forward += ["--cmd-with", args.cmd_with, "--cmd-without", args.cmd_without or ""]
    for t in args.task or ():
        forward += ["--task", t]
    return run_eval.main(forward)


if __name__ == "__main__":
    raise SystemExit(main())
