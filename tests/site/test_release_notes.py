"""site/release_notes.py: the errata changed between two refs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "site"))


@pytest.fixture(scope="module")
def notes():
    import release_notes

    return release_notes


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_a_range_lists_only_its_own_changes(notes):
    try:
        last = _git("rev-list", "--first-parent", "-1", "HEAD", "--", "data/")
        before = _git("rev-parse", f"{last}^1")
    except subprocess.CalledProcessError:
        pytest.skip("no git history here")
    one = notes.section(REPO, before, last)
    assert one.startswith(notes.MARKER) and "## Errata changed in this release" in one
    assert "- **" in one
    empty = notes.section(REPO, last, last)
    assert "No errata record changed." in empty
