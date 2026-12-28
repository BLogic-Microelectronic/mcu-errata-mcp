"""run.py --resume, run_eval.py --resume and the Gemini CLI settings; no model is called."""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PRE = REPO / "evals" / "behaviour" / "preregistered"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

gemini = _load("behaviour_gemini_settings", PRE / "gemini_settings.py")
run = _load("behaviour_run", PRE / "run.py")


def _task_id() -> str:
    return run.load_tasks()[0].id


@pytest.fixture(autouse=True)
def _restore_run_eval(monkeypatch):
    # run.main points run_eval at this study's tasks and checks; undo that for
    # the tests of tests/query/eval that share the module.
    for name in ("CHECKS", "check_answer", "load_tasks"):
        monkeypatch.setattr(run.run_eval, name, getattr(run.run_eval, name))


def test_gemini_homes_differ_only_in_the_server(tmp_path):
    user = tmp_path / "user-gemini"
    user.mkdir()
    (user / "settings.json").write_text(json.dumps(
        {"security": {"auth": {"selectedType": "oauth-personal"}}, "mcpServers": {"other": {"command": "x"}}}
    ))
    (user / "oauth_creds.json").write_text("{}")
    with_cmd, without_cmd = gemini.write(tmp_path / "homes", "gemini-2.5-pro", user)
    for cmd, name, servers in (
        (with_cmd, "gemini-home-with", ["mcu-errata-mcp"]),
        (without_cmd, "gemini-home-without", []),
    ):
        gdir = tmp_path / "homes" / name / ".gemini"
        doc = json.loads((gdir / "settings.json").read_text(encoding="utf-8"))
        # The user's own MCP servers are not carried over; the sign-in is.
        assert sorted(doc["mcpServers"]) == servers
        assert doc["security"] == {"auth": {"selectedType": "oauth-personal"}}
        assert (gdir / "oauth_creds.json").is_symlink()
        assert (gdir / "oauth_creds.json").resolve() == (user / "oauth_creds.json").resolve()
        policy = (gdir / "policies" / "mcu-errata-eval.toml").read_text(encoding="utf-8")
        assert 'toolName = ["google_web_search", "web_fetch"]' in policy
        assert 'decision = "deny"' in policy
        assert shlex.split(cmd) == [
            "env", f"GEMINI_CLI_HOME={(tmp_path / 'homes' / name).resolve()}",
            "gemini", "--model", "gemini-2.5-pro", "--output-format", "text", "--skip-trust",
        ]
    server = json.loads((tmp_path / "homes" / "gemini-home-with" / ".gemini" / "settings.json").read_text(encoding="utf-8"))
    server = server["mcpServers"]["mcu-errata-mcp"]
    assert server["trust"] is True
    assert server["args"] == ["run", "--project", str(REPO), "mcu-errata-mcp"]


def test_gemini_settings_prints_run_py_flags(tmp_path, capsys):
    assert gemini.main(["--gemini-model", "gemini-2.5-pro", "--home-root", str(tmp_path)]) == 0
    argv = shlex.split(capsys.readouterr().out)
    assert argv[0] == "--cmd-with" and argv[2] == "--cmd-without"
    # The home folders are the GEMINI_CLI_HOME of each command (quoted on
    # Windows, where the path has backslashes).
    assert re.search(r"gemini-home-with\b(?!out)", argv[1])
    assert re.search(r"gemini-home-without\b", argv[3])


def test_resume_keeps_saved_answers_and_calls_no_agent(tmp_path):
    task = _task_id()
    answers = tmp_path / "answers"
    answers.mkdir()
    for n in range(1, 6):
        for condition in ("with", "without"):
            (answers / f"{task}-{condition}-{n}.md").write_text("No code here.\n")
    args = ["--model", "test/none", "--out", str(tmp_path), "--task", task,
            "--cmd-with", "false", "--cmd-without", "false"]
    # Without --resume the agent ("false") is called and the run stops.
    assert run.main(args) == 3
    first = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert run.main(args + ["--resume"]) == 0
    assert json.loads((tmp_path / "run.json").read_text(encoding="utf-8")) == first
    results = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert len(results) == 10 and all(r["passed"] is None for r in results)

def test_resume_refuses_another_model(tmp_path):
    (tmp_path / "run.json").write_text(json.dumps({"model": "a/b", "trials": 5}))
    with pytest.raises(SystemExit):
        run.main(["--model", "c/d", "--out", str(tmp_path), "--resume"])
