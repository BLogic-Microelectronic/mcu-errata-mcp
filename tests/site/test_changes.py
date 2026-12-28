"""site/changes.py and the feeds: data changes read from git history."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import xml.dom.minidom
from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "data"


def _module(name: str):
    sys.path.insert(0, str(REPO / "site"))
    spec = importlib.util.spec_from_file_location(name, REPO / "site" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look their module up here
    spec.loader.exec_module(mod)
    return mod


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True, capture_output=True,
    )


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    root = tmp_path_factory.mktemp("repo")
    _git(root, "init", "-q", "-b", "main")
    shutil.copytree(FIXTURES, root / "data")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "Add the fake data")
    f = next((root / "data").glob("*/*/errata-*.yaml"))
    text = f.read_text(encoding="utf-8")
    old = next(line for line in text.splitlines() if line.strip().startswith("title:"))
    f.write_text(text.replace(old, old.split(":", 1)[0] + ': "A new title"', 1))
    _git(root, "commit", "-q", "-am", "Change one title")
    return root, f


def test_changes_list_added_and_changed_ids(history):
    root, f = history
    changes = _module("changes").changes(root)
    assert [c.title for c in changes] == ["Change one title"]  # the root commit has no parent to compare
    (fam,) = changes[0].families
    assert (fam.vendor, fam.family) == (f.parent.parent.name, f.parent.name)
    assert len(fam.changed) == 1 and not fam.added and not fam.removed


def test_feeds_are_valid_atom(history, tmp_path):
    root, _ = history
    site = _module("build_site")
    ds = load_dataset(root / "data")
    out = tmp_path / "_site"
    pages = site.build(ds, out)
    n = site.write_history(ds, out, pages, _module("changes").changes(root), "https://example.invalid/")
    assert n == 3  # all, the vendor, the family
    for feed in out.rglob("*.atom"):
        doc = xml.dom.minidom.parse(str(feed))
        assert doc.documentElement.tagName == "feed"
        assert doc.getElementsByTagName("entry")
    notes = (out / "changes.html").read_text(encoding="utf-8")
    assert "Change one title" in notes and "1 changed" in notes
