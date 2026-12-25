"""What changed in the errata data, commit by commit, from git history.

For each commit on the first-parent line of ``main`` that touches ``data/``,
compare every changed errata file with its first parent and list the errata
ids added, changed and removed, by vendor and family. ``build_site.py``
turns the result into Atom feeds and the release-notes page.

Only the repository's own history is read (``git log``, ``git diff``,
``git show``); nothing is fetched.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_ERRATA = re.compile(r"^data/([^/]+)/([^/]+)/errata-[^/]+\.yaml$")
_PR = re.compile(r"^Merge pull request #(\d+) from ")


@dataclass
class FamilyChange:
    vendor: str
    family: str
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.added) + len(self.changed) + len(self.removed)


@dataclass
class Change:
    commit: str
    date: str  # ISO 8601 with offset, the commit date
    title: str
    pr: int | None
    families: list[FamilyChange]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


class _Blobs:
    """Parsed errata files by blob id, read through one ``git cat-file --batch``."""

    def __init__(self, repo: Path):
        self._proc = subprocess.Popen(
            ["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        self._cache: dict[str, dict[str, object]] = {}

    def records(self, blob: str) -> dict[str, object]:
        if set(blob) == {"0"}:
            return {}
        if blob not in self._cache:
            assert self._proc.stdin and self._proc.stdout
            self._proc.stdin.write(blob.encode() + b"\n")
            self._proc.stdin.flush()
            header = self._proc.stdout.readline().split()
            size = int(header[2]) if len(header) == 3 else 0
            text = self._proc.stdout.read(size).decode("utf-8", "replace") if size else ""
            if size:
                self._proc.stdout.read(1)  # the newline after the content
            self._cache[blob] = _parse(text)
        return self._cache[blob]

    def close(self) -> None:
        if self._proc.stdin:
            self._proc.stdin.close()
        self._proc.wait()


def _parse(text: str) -> dict[str, object]:
    try:
        doc = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError:
        return {}
    if not isinstance(doc, dict) or not isinstance(doc.get("records"), list):
        return {}
    return {r["id"]: r for r in doc["records"] if isinstance(r, dict) and "id" in r}


def changes(repo: Path, ref: str = "HEAD", limit: int | None = None) -> list[Change]:
    """Data changes on the first-parent history of ``ref``, newest first."""
    log = _git(repo, "log", "--first-parent", "--format=%H%x09%P%x09%cI%x09%s%x09%b%x1e", ref, "--", "data/")
    out: list[Change] = []
    blobs = _Blobs(repo)
    try:
        _collect(repo, log, blobs, out, limit)
    finally:
        blobs.close()
    return out


def _collect(repo: Path, log: str, blobs: _Blobs, out: list[Change], limit: int | None) -> None:
    for entry in log.split("\x1e"):
        entry = entry.strip("\n")
        if not entry:
            continue
        sha, parents, date, subject, body = (entry.split("\t", 4) + [""])[:5]
        parent = parents.split()[0] if parents else None
        if parent is None:
            continue
        m = _PR.match(subject)
        title = next((ln.strip() for ln in body.splitlines() if ln.strip()), subject) if m else subject
        diff = _git(repo, "diff", "--raw", "--no-renames", "--abbrev=40", parent, sha, "--", "data/")
        fams: dict[tuple[str, str], FamilyChange] = {}
        for line in diff.splitlines():
            meta, path = line.split("\t", 1)
            fm = _ERRATA.match(path)
            if not fm:
                continue
            _, _, old_blob, new_blob, _ = meta.split()
            old = blobs.records(old_blob)
            new = blobs.records(new_blob)
            fc = fams.setdefault(fm.groups(), FamilyChange(*fm.groups()))
            fc.added += sorted(set(new) - set(old))
            fc.removed += sorted(set(old) - set(new))
            fc.changed += sorted(i for i in set(new) & set(old) if new[i] != old[i])
        # An id moved between files of one family is neither added nor removed.
        for fc in fams.values():
            moved = set(fc.added) & set(fc.removed)
            fc.added = sorted(set(fc.added) - moved)
            fc.removed = sorted(set(fc.removed) - moved)
            fc.changed = sorted(set(fc.changed) | moved)
        families = sorted((f for f in fams.values() if f.total), key=lambda f: (f.vendor, f.family))
        if families:
            out.append(Change(sha, date, title, int(m.group(1)) if m else None, families))
            if limit is not None and len(out) >= limit:
                break
