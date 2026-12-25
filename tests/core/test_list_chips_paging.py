"""list_chips answers in pages, so an unfiltered call stays small."""

from __future__ import annotations

import json

import pytest
from mcu_errata_mcp.core import load_dataset
from mcu_errata_mcp.core.tools import (
    LIST_CHIPS_FULL_PAGE,
    LIST_CHIPS_MAX_CHARS,
    LIST_CHIPS_MAX_PAGE,
    LIST_CHIPS_SHORT_PAGE,
    make_core_tools,
)


@pytest.fixture(scope="module")
def dataset():
    ds = load_dataset()
    if len(ds.chips()) <= LIST_CHIPS_SHORT_PAGE:
        pytest.skip("too little data on this branch to page")
    return ds


@pytest.fixture(scope="module")
def list_chips(dataset):
    return make_core_tools(dataset)["list_chips"]


def _keys(chips):
    return [(c["vendor"], c["family"], tuple(c["part_numbers"])) for c in chips]


def test_unfiltered_first_page_is_small_and_says_how_to_go_on(dataset, list_chips):
    out = list_chips()
    assert out["count"] == len(dataset.chips())
    assert out["offset"] == 0
    assert len(out["chips"]) == LIST_CHIPS_SHORT_PAGE
    assert out["next_offset"] == LIST_CHIPS_SHORT_PAGE
    assert any("offset 100" in n for n in out["notes"])
    assert any("Vendors: " in n for n in out["notes"])
    assert len(json.dumps(out, separators=(",", ":"))) < 16_000


def test_pages_cover_every_chip_once_in_order(dataset, list_chips):
    seen = []
    offset = 0
    while True:
        out = list_chips(offset=offset)
        seen.extend(_keys(out["chips"]))
        if "next_offset" not in out:
            break
        offset = out["next_offset"]
    expected = [(c.vendor, c.family, tuple(c.part_numbers)) for c in dataset.chips()]
    assert seen == expected


def test_full_entries_use_the_smaller_page(dataset, list_chips):
    vendor = max({c.vendor for c in dataset.chips()}, key=lambda v: len(dataset.chips(v)))
    out = list_chips(vendor=vendor)
    assert 0 < len(out["chips"]) <= min(LIST_CHIPS_FULL_PAGE, out["count"])
    if len(out["chips"]) < out["count"]:
        assert out["next_offset"] == len(out["chips"])
    assert "revisions" in out["chips"][0]


def test_limit_is_capped_and_a_past_the_end_offset_is_empty(dataset, list_chips):
    out = list_chips(limit=10_000)
    assert 0 < len(out["chips"]) <= min(LIST_CHIPS_MAX_PAGE, len(dataset.chips()))
    assert out["next_offset"] == len(out["chips"])
    out = list_chips(offset=10_000)
    assert out["chips"] == [] and "next_offset" not in out
    assert out["count"] == len(dataset.chips())


def test_a_family_that_fits_in_one_page_has_no_next_offset(dataset, list_chips):
    family = dataset.chips()[0].family
    out = list_chips(family=family)
    assert "next_offset" not in out
    assert out["count"] == len(out["chips"])


def _size(answer):
    return len(json.dumps(answer, ensure_ascii=False, separators=(",", ":")))


@pytest.mark.parametrize("limit", [None, LIST_CHIPS_MAX_PAGE])
def test_every_page_stays_within_the_token_budget(dataset, list_chips, limit):
    """No list_chips page passes about 3,000 tokens, whatever the filter and limit,
    and paging through a vendor still reaches every chip group."""
    filters = [{}] + [{"vendor": v} for v in sorted({c.vendor for c in dataset.chips()})]
    filters += [{"family": f} for f in sorted({c.family for c in dataset.chips()})]
    for f in filters:
        seen, offset = 0, 0
        while True:
            out = list_chips(offset=offset, limit=limit, **f)
            assert _size(out) <= LIST_CHIPS_MAX_CHARS, (f, offset)
            seen += len(out["chips"])
            if "next_offset" not in out:
                break
            assert out["next_offset"] > offset
            offset = out["next_offset"]
        assert seen == out["count"], f
