"""site/build_site.py: one page per chip group, every value escaped."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest
from mcu_errata_mcp.core import load_dataset

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "data"


def _site():
    spec = importlib.util.spec_from_file_location("build_site", REPO / "site" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    data = tmp_path_factory.mktemp("data") / "data"
    shutil.copytree(FIXTURES, data)
    f = next(data.glob("*/*/errata-*.yaml"))
    text = f.read_text()
    title = next(line for line in text.splitlines() if line.strip().startswith("title:"))
    f.write_text(text.replace(title, title.split(":", 1)[0] + ': "Fake <script>alert(1)</script> & co"', 1))
    ds = load_dataset(data)
    out = tmp_path_factory.mktemp("site") / "_site"
    pages = _site().build(ds, out)
    return ds, out, pages


def test_one_page_per_chip_group_and_an_index(built):
    ds, out, pages = built
    assert len(pages) == len(ds.chips())
    index = (out / "index.html").read_text()
    for chip in ds.chips():
        page = out / pages[chip.key]
        assert page.is_file()
        assert f'href="{pages[chip.key]}"' in index
        html = page.read_text()
        for r in ds.records_for_chip(chip):
            assert f'id="{r.id}"' in html
            assert r.source.url in html
    assert (out / "style.css").is_file() and (out / ".nojekyll").is_file()


def test_values_are_escaped(built):
    _, out, _ = built
    text = "".join(p.read_text() for p in out.rglob("*.html"))
    assert "<script>alert(1)" not in text
    assert "Fake &lt;script&gt;alert(1)&lt;/script&gt; &amp; co" in text


def test_pages_load_nothing_from_other_sites(built):
    _, out, _ = built
    for p in out.rglob("*.html"):
        text = p.read_text()
        assert "<script src" not in text
        assert 'rel="stylesheet" href="http' not in text


def test_the_bundled_data_builds(tmp_path):
    pages = _site().build(load_dataset(), tmp_path / "_site")
    assert len(pages) >= 700
    page = (tmp_path / "_site" / pages["nordic/nrf52/nRF52840"]).read_text()
    assert "nrfx_twim.c#L165" in page  # handled_by link (P26)


def test_titles_and_search_index(built):
    import json

    ds, out, pages = built
    for chip in ds.chips():
        html = (out / pages[chip.key]).read_text()
        assert "silicon errata" in html.split("<title>", 1)[1].split("</title>", 1)[0]
        assert '<meta name="description"' in html
    data = json.loads((out / "search.json").read_text())
    assert len(data["groups"]) == len(ds.chips())
    ids = {r[0] for r in data["errata"]}
    assert ids == {r.id for r in ds.records}
    for r in data["errata"]:
        assert (out / data["groups"][r[2]][0]).is_file()
    assert "search.json" in (out / "search.html").read_text()
