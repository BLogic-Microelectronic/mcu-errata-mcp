#!/usr/bin/env python3
"""Set up Gemini CLI for the two conditions and print run.py's agent commands.

    uv run python evals/behaviour/preregistered/gemini_settings.py --gemini-model gemini-2.5-pro

Gemini CLI takes no MCP config path on its command line, so each condition
gets its own Gemini home folder, passed through ``GEMINI_CLI_HOME``, with its
own ``.gemini/settings.json``. (System settings, through
``GEMINI_CLI_SYSTEM_SETTINGS_PATH``, are not an option: Gemini CLI loads them
only from a root-owned folder.)

* ``gemini-home-with`` starts this checkout's mcu-errata-mcp server, marked
  ``trust`` because headless Gemini CLI refuses tool calls that would ask for
  confirmation;
* ``gemini-home-without`` defines no MCP server.

Both turn off ``google_web_search`` and ``web_fetch`` with a policy rule, as
run_eval.py does for the Claude CLI, and load no ``GEMINI.md`` or extension from the user's own
home. Both keep the user's sign-in: the ``security.auth`` part of
``~/.gemini/settings.json`` is copied, and the sign-in files in ``~/.gemini``
are linked, never copied. The homes live outside the repository (default
``~/.cache/mcu-errata-mcp-eval``) so that nothing of the sign-in can be
committed with the results. The model is given by its concrete name, because
the ``auto`` alias may resolve to another model between trials.
"""

from __future__ import annotations

import argparse
import json
import shlex
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SERVER = "mcu-errata-mcp"
WEB_TOOLS = ["google_web_search", "web_fetch"]
# A user-tier policy rule: "deny" removes the tools from what the model sees.
POLICY = (
    "# Written by evals/behaviour/preregistered/gemini_settings.py\n"
    "[[rule]]\n"
    f"toolName = {json.dumps(WEB_TOOLS)}\n"
    'decision = "deny"\n'
    "priority = 900\n"
)
# Gemini CLI's sign-in files in ~/.gemini (Google account sign-in).
AUTH_FILES = ("oauth_creds.json", "google_accounts.json")
DEFAULT_ROOT = Path.home() / ".cache" / "mcu-errata-mcp-eval"


def settings(with_server: bool, auth: dict | None = None, repo: Path = REPO) -> dict:
    servers = {}
    if with_server:
        servers[SERVER] = {
            "command": "uv",
            "args": ["run", "--project", str(repo), SERVER],
            "trust": True,
            # The server loads its dataset at start; Gemini CLI's `mcp list` waits only 5 s.
            "timeout": 60000,
        }
    doc: dict = {"mcpServers": servers}
    if auth:
        doc["security"] = {"auth": auth}
    return doc


def command(home: Path, model: str) -> str:
    return " ".join(
        [
            "env",
            f"GEMINI_CLI_HOME={shlex.quote(str(home))}",
            "gemini",
            "--model",
            shlex.quote(model),
            "--output-format",
            "text",
            "--skip-trust",
        ]
    )


def _user_auth(user_gemini: Path) -> dict | None:
    try:
        doc = json.loads((user_gemini / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    auth = (doc.get("security") or {}).get("auth")
    return auth if isinstance(auth, dict) else None


def write(root: Path, model: str, user_gemini: Path | None = None) -> tuple[str, str]:
    user_gemini = user_gemini or Path.home() / ".gemini"
    auth = _user_auth(user_gemini)
    cmds = []
    for name, with_server in (("gemini-home-with", True), ("gemini-home-without", False)):
        home = (root / name).resolve()
        gdir = home / ".gemini"
        gdir.mkdir(parents=True, exist_ok=True)
        (gdir / "settings.json").write_text(
            json.dumps(settings(with_server, auth), indent=2) + "\n", encoding="utf-8"
        )
        (gdir / "policies").mkdir(exist_ok=True)
        (gdir / "policies" / "mcu-errata-eval.toml").write_text(POLICY, encoding="utf-8")
        for f in AUTH_FILES:
            src, dst = user_gemini / f, gdir / f
            if src.exists() and not dst.exists():
                dst.symlink_to(src)
        cmds.append(command(home, model))
    return cmds[0], cmds[1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--gemini-model", required=True, help="concrete model name, e.g. gemini-2.5-pro")
    ap.add_argument("--home-root", type=Path, default=DEFAULT_ROOT, help="where the two Gemini homes go")
    args = ap.parse_args(argv)
    with_cmd, without_cmd = write(args.home_root, args.gemini_model)
    print(f"--cmd-with {shlex.quote(with_cmd)} --cmd-without {shlex.quote(without_cmd)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
