"""site/release_notes.py: the errata changed between two refs.

The history is a small fixed repository built in a temporary directory, so
the test does not depend on what the last commits of this repository change.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "data"
sys.path.insert(0, str(REPO / "site"))


@pytest.fixture(scope="module")
def notes():
    import release_notes

    return release_notes


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _replace_first(path: Path, key: str, value: str) -> None:
    text = path.read_text(encoding="utf-8")
    old = next(line for line in text.splitlines() if line.strip().startswith(f"{key}:"))
    path.write_text(text.replace(old, f"{old.split(':', 1)[0]}: {value}", 1))


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """base -> merge of PR #7 (one errata title changed) -> a revision-map-only commit."""
    root = tmp_path_factory.mktemp("repo")
    _git(root, "init", "-q", "-b", "main")
    shutil.copytree(FIXTURES, root / "data")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "Add the fake data")
    base = _git(root, "rev-parse", "HEAD")

    _git(root, "checkout", "-q", "-b", "fake/title")
    errata = next((root / "data").glob("*/*/errata-*.yaml"))
    _replace_first(errata, "title", '"A new title"')
    _git(root, "commit", "-q", "-am", "Change one title")
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "fake/title", "-m", "Merge pull request #7 from fake/title",
         "-m", "Change one title")
    merge = _git(root, "rev-parse", "HEAD")

    revisions = next((root / "data").glob("*/*/revisions-*.yaml"))
    revisions.write_text(revisions.read_text(encoding="utf-8") + "# a comment, no errata record\n")
    _git(root, "commit", "-q", "-am", "Touch only a revision map")
    last = _git(root, "rev-parse", "HEAD")
    return root, errata, base, merge, last


def test_a_range_lists_only_its_own_changes(notes, history):
    root, errata, base, merge, last = history
    vendor, family = errata.parent.parent.name, errata.parent.name

    one = notes.section(root, base, merge)
    assert one.startswith(notes.MARKER) and "## Errata changed in this release" in one
    lines = [ln for ln in one.splitlines() if ln.startswith("- **")]
    assert len(lines) == 1
    assert family in lines[0] and "1 changed" in lines[0] and "(#7)" in lines[0]
    assert vendor in lines[0] or notes.VENDOR_NAMES.get(vendor, vendor) in lines[0]

    # The last commit changes a revision map only, so it adds no errata change.
    assert "No errata record changed." in notes.section(root, merge, last)
    assert notes.section(root, base, last) == one
    assert "No errata record changed." in notes.section(root, merge, merge)
