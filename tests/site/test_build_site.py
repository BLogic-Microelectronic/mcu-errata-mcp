"""site/build_site.py: one page per chip group, every value escaped."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "data"


def _site():
    spec = importlib.util.spec_from_file_location("build_site", REPO / "site" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_site"] = mod  # a dataclass looks its module up here
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    data = tmp_path_factory.mktemp("data") / "data"
    shutil.copytree(FIXTURES, data)
    f = next(data.glob("*/*/errata-*.yaml"))
    text = f.read_text(encoding="utf-8")
    title = next(line for line in text.splitlines() if line.strip().startswith("title:"))
    f.write_text(text.replace(title, title.split(":", 1)[0] + ': "Fake <script>alert(1)</script> & co"', 1))
    ds = load_dataset(data)
    out = tmp_path_factory.mktemp("site") / "_site"
    pages = _site().build(ds, out)
    return ds, out, pages


def test_one_page_per_chip_group_and_an_index(built):
    ds, out, pages = built
    assert len(pages) == len(ds.chips())
    index = (out / "index.html").read_text(encoding="utf-8")
    for chip in ds.chips():
        page = out / pages[chip.key]
        assert page.is_file()
        assert f'href="{pages[chip.key]}"' in index
        html = page.read_text(encoding="utf-8")
        for r in ds.records_for_chip(chip):
            assert f'id="{r.id}"' in html
            assert r.source.url in html
    assert (out / "style.css").is_file() and (out / ".nojekyll").is_file()


def test_values_are_escaped(built):
    _, out, _ = built
    text = "".join(p.read_text(encoding="utf-8") for p in out.rglob("*.html"))
    assert "<script>alert(1)" not in text
    assert "Fake &lt;script&gt;alert(1)&lt;/script&gt; &amp; co" in text


def test_pages_load_nothing_from_other_sites(built):
    _, out, _ = built
    for p in out.rglob("*.html"):
        text = p.read_text(encoding="utf-8")
        assert "<script src" not in text
        assert 'rel="stylesheet" href="http' not in text


def test_the_bundled_data_builds(tmp_path):
    pages = _site().build(load_dataset(), tmp_path / "_site")
    assert len(pages) >= 700
    page = (tmp_path / "_site" / pages["nordic/nrf52/nRF52840"]).read_text(encoding="utf-8")
    assert "nrfx_twim.c#L165" in page  # handled_by link (P26)


def test_titles_and_search_index(built):
    import json

    ds, out, pages = built
    for chip in ds.chips():
        html = (out / pages[chip.key]).read_text(encoding="utf-8")
        assert "silicon errata" in html.split("<title>", 1)[1].split("</title>", 1)[0]
        assert '<meta name="description"' in html
    data = json.loads((out / "search.json").read_text(encoding="utf-8"))
    assert len(data["groups"]) == len(ds.chips())
    ids = {r[0] for r in data["errata"]}
    assert ids == {r.id for r in ds.records}
    for r in data["errata"]:
        assert (out / data["groups"][r[2]][0]).is_file()
    assert "search.json" in (out / "search.html").read_text(encoding="utf-8")


def test_freshness_reports_reach_the_notes_and_feeds(tmp_path):
    import json

    sys.path.insert(0, str(REPO / "importers"))
    from freshness_report import write_report

    site = _site()
    load_checks, notes_page, atom = site.load_checks, site.notes_page, site.atom

    class R:
        def __init__(self, doc, problems, error=None):
            self.document_id, self.problems, self.error = doc, problems, error

    folder = tmp_path / "fresh"
    folder.mkdir()
    write_report(folder / "st.json", "st", [R("ES0182", ["x", "y"]), R("ES0206", []), R("ES0290", [], "timeout")])
    (folder / "junk.json").write_text(json.dumps({"vendor": "Bad Vendor!", "checked_at": "x", "documents": []}))
    data = json.loads((folder / "st.json").read_text(encoding="utf-8"))
    assert [d["status"] for d in data["documents"]] == ["differs", "current", "error"]
    assert data["documents"][0]["problems"] == 2

    reports, checks = load_checks(folder)
    assert [r["vendor"] for r in reports] == ["st"]
    assert {(k.document_id, k.status) for k in checks} == {("ES0182", "differs"), ("ES0290", "error")}
    html = notes_page([], {}, reports)
    assert "1 no longer matches the data (ES0182)" in html and "could not be read (ES0290)" in html

    feed = atom("t", "feeds/st.atom", [], {}, "https://example.org/", checks)
    assert feed.count("<entry>") == 2 and "ES0182: the STMicroelectronics document no longer matches" in feed
