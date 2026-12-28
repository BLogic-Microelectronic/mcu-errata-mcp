"""The README as PyPI shows it: relative links made into GitHub addresses.

PyPI shows the package's long description, the README, but it has none of the
repository's other files, so a relative link such as ``docs/COVERAGE.md`` or the
banner ``docs/assets/banner.svg`` opens nothing there. ``setup.py`` passes the
README through :func:`pypi_readme` when the package is built:

- a link to a file becomes ``https://github.com/<repo>/blob/<ref>/<path>``;
- a link ending in ``/`` (a directory) becomes ``.../tree/<ref>/<path>``;
- an image (``![...](...)`` or ``<img src>``) becomes
  ``https://raw.githubusercontent.com/<repo>/<ref>/<path>``, the file itself.

Links with a scheme (``https:``, ``mailto:``), links to a place on the same page
(``#quick-start``) and text in fenced code blocks are left as they are. ``ref`` is
the release tag, so the links open the files as they were in that release.

The checkout of this file is not needed at run time; it is in the package only
because ``setup.py`` loads it from ``src/core`` the way it loads ``index.py``.

Run as a script to check built packages::

    python -I src/core/pypi_readme.py dist/*.whl dist/*.tar.gz

It prints every relative link left in their long descriptions and exits 1 if
there is one.
"""

from __future__ import annotations

import re
import sys
import tarfile
import zipfile
from email.parser import Parser
from pathlib import Path

# [text](target "title") and ![alt](target). The text may span lines and hold
# one level of brackets.
_MD_LINK = re.compile(
    r"(?P<bang>!?)\[(?P<text>(?:[^\[\]]|\[[^\[\]]*\])*)\]"
    r"\((?P<target>[^)\s]+)(?P<title>\s+\"[^\"]*\")?\)"
)
# <a href="..."> and <img src="...">.
_HTML_ATTR = re.compile(r"(?P<attr>\b(?:href|src))=\"(?P<target>[^\"]*)\"")
# [label]: target, at the start of a line.
_MD_REF = re.compile(r"^(?P<head> {0,3}\[[^\]]+\]:[ \t]*)(?P<target>\S+)", re.MULTILINE)
_FENCE = re.compile(r"^ {0,3}(```|~~~)")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def is_relative(target: str) -> bool:
    """True for a link that only works inside the repository checkout."""
    return bool(target) and not (
        target.startswith(("#", "//")) or _SCHEME.match(target)
    )


def _absolute(target: str, *, repo: str, ref: str, image: bool) -> str:
    path, sep, rest = target.partition("#")
    path, qsep, query = path.partition("?")
    suffix = (qsep + query if qsep else "") + (sep + rest if sep else "")
    parts = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    clean = "/".join(parts)
    if image:
        return f"https://raw.githubusercontent.com/{repo}/{ref}/{clean}{suffix}"
    kind = "tree" if path.endswith("/") or not clean else "blob"
    tail = f"/{clean}" if clean else ""
    if kind == "tree" and clean:
        tail += "/"
    return f"https://github.com/{repo}/{kind}/{ref}{tail}{suffix}"


def _rewrite_segment(text: str, *, repo: str, ref: str) -> str:
    def md(m: re.Match) -> str:
        target = m.group("target")
        if not is_relative(target):
            return m.group(0)
        new = _absolute(target, repo=repo, ref=ref, image=bool(m.group("bang")))
        return f"{m.group('bang')}[{m.group('text')}]({new}{m.group('title') or ''})"

    def html(m: re.Match) -> str:
        target = m.group("target")
        if not is_relative(target):
            return m.group(0)
        new = _absolute(target, repo=repo, ref=ref, image=m.group("attr") == "src")
        return f'{m.group("attr")}="{new}"'

    def ref_def(m: re.Match) -> str:
        target = m.group("target")
        if not is_relative(target):
            return m.group(0)
        return m.group("head") + _absolute(target, repo=repo, ref=ref, image=False)

    text = _MD_LINK.sub(md, text)
    text = _HTML_ATTR.sub(html, text)
    return _MD_REF.sub(ref_def, text)


def _segments(text: str):
    """(is_code, chunk) pieces of ``text``, split at fenced code blocks."""
    chunk: list[str] = []
    fence = None
    for line in text.splitlines(keepends=True):
        m = _FENCE.match(line)
        if fence is None and m:
            if chunk:
                yield False, "".join(chunk)
            chunk, fence = [line], m.group(1)
        elif fence is not None and m and m.group(1) == fence:
            chunk.append(line)
            yield True, "".join(chunk)
            chunk, fence = [], None
        else:
            chunk.append(line)
    if chunk:
        yield fence is not None, "".join(chunk)


def pypi_readme(text: str, *, repo: str, ref: str) -> str:
    """``text`` with every relative link outside code blocks made absolute."""
    return "".join(
        chunk if code else _rewrite_segment(chunk, repo=repo, ref=ref)
        for code, chunk in _segments(text)
    )


def relative_links(text: str) -> list[str]:
    """Relative link targets left in ``text`` outside fenced code blocks."""
    found: list[str] = []
    for code, chunk in _segments(text):
        if code:
            continue
        for rx in (_MD_LINK, _HTML_ATTR, _MD_REF):
            found += [m.group("target") for m in rx.finditer(chunk)
                      if is_relative(m.group("target"))]
    return found


def long_description(path: Path) -> str:
    """The long description in a built wheel (METADATA) or sdist (PKG-INFO)."""
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as zf:
            name = next(n for n in zf.namelist()
                        if n.endswith(".dist-info/METADATA"))
            raw = zf.read(name).decode("utf-8")
    else:
        with tarfile.open(path) as tf:
            member = next(m for m in tf.getmembers()
                          if m.name.count("/") == 1 and m.name.endswith("/PKG-INFO"))
            raw = tf.extractfile(member).read().decode("utf-8")
    message = Parser().parsestr(raw)
    return message.get_payload() or message.get("Description", "")


def main(argv: list[str] | None = None) -> int:
    paths = [Path(p) for p in (sys.argv[1:] if argv is None else argv)]
    if not paths:
        print("usage: pypi_readme.py PACKAGE...", file=sys.stderr)
        return 2
    bad = 0
    for path in paths:
        text = long_description(path)
        if not text.strip():
            print(f"{path.name}: no long description")
            bad += 1
            continue
        left = relative_links(text)
        for target in left:
            print(f"{path.name}: relative link {target}")
        bad += len(left)
        if not left:
            print(f"{path.name}: no relative links")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
