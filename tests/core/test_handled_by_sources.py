"""handled_by entries read from SDK code (P26) link to it at a fixed release."""

from __future__ import annotations

import pytest
from mcu_errata_mcp.core import DataValidationError, load_dataset

# The GitHub repository each component's source_url must be in.
REPOS = {
    "nrfx": "NordicSemiconductor/nrfx",
    "nrf-mdk": "NordicSemiconductor/nrfx",
    "esp-idf": "espressif/esp-idf",
    "stm32f4xx-hal-driver": "STMicroelectronics/stm32f4xx-hal-driver",
    "stm32h7xx-hal-driver": "STMicroelectronics/stm32h7xx-hal-driver",
}


@pytest.fixture(scope="module")
def dataset():
    return load_dataset()


def _linked(ds):
    return [(r, h) for r in ds.records for h in r.workaround.handled_by if h.source_url]


def test_fifty_errata_are_linked_to_sdk_code(dataset):
    errata = {(r.vendor, r.family, r.vendor_ref or r.title) for r, _ in _linked(dataset)}
    assert len(errata) >= 50
    assert {h.component for _, h in _linked(dataset)} >= {"nrfx", "esp-idf", "stm32f4xx-hal-driver"}


def test_links_point_at_the_component_repository(dataset):
    for r, h in _linked(dataset):
        assert h.symbol_or_file, r.id
        repo = REPOS.get(h.component)
        assert repo, f"{r.id}: no repository known for {h.component}"
        assert h.source_url.startswith(f"https://github.com/{repo}/blob/"), r.id


def test_default_off_workarounds_say_so(dataset):
    for r, h in _linked(dataset):
        if r.vendor_ref in ("Anomaly 58", "Anomaly 109", "Anomaly 174") and r.family == "nrf52":
            assert h.note and h.note.startswith("off by default"), r.id


def test_a_branch_link_is_rejected(tmp_path):
    import shutil
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "fixtures" / "data"
    shutil.copytree(src, tmp_path / "data")
    f = next((tmp_path / "data").glob("*/*/errata-*.yaml"))
    text = f.read_text(encoding="utf-8")
    marker = "      status: partial\n"
    assert marker in text
    text = text.replace(
        marker,
        marker + "      handled_by:\n        - component: acme-sdk\n"
        "          symbol_or_file: fix() in fix.c\n"
        "          source_url: https://github.com/acme/sdk/blob/main/fix.c#L1\n",
        1,
    )
    f.write_text(text)
    with pytest.raises(DataValidationError, match="points at branch 'main'"):
        load_dataset(tmp_path / "data")
