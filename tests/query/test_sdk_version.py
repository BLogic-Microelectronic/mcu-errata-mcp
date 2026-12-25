"""check_before_coding(sdk=...): does the user's SDK already apply a workaround?"""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcu_errata_mcp.core import build_server, load_dataset
from mcu_errata_mcp.query import sdk


@pytest.fixture(scope="module")
def server():
    s, _ = build_server(load_dataset())
    return s


def _call(server, **args):
    r = asyncio.run(server.call_tool("check_before_coding", args))
    answer = json.loads(r.content[0].text)
    assert r.structured_content == answer
    return answer


def _verdicts(answer):
    return {e["id"]: e["handled_by_your_sdk"] for e in answer["errata"] if "handled_by_your_sdk" in e}


def test_since_decides(server):
    fifo = "espressif-esp32-can-rx-fifo-overrun-64-unrecoverable"
    assert _verdicts(_call(server, chip="ESP32", peripheral="can", sdk="ESP-IDF v5.1.2"))[fifo] == "yes"
    assert _verdicts(_call(server, chip="ESP32", peripheral="can", sdk="esp-idf 4.2"))[fifo] == "no"


def test_code_read_at_a_tag(server):
    twim = "nordic-nrf52-i2c-twim-400khz-scl-low-short"
    newer = _call(server, chip="nRF52840", peripheral="i2c", sdk="nrfx 4.8.0")
    assert _verdicts(newer)[twim] == "yes"
    assert any("already applies" in n and twim in n for n in newer["notes"])
    assert _verdicts(_call(server, chip="nRF52840", peripheral="i2c", sdk="nrfx 3.4"))[twim] == "unknown"


def test_an_sdk_that_handles_nothing_here(server):
    answer = _call(server, chip="STM32F407VG", peripheral="i2c", sdk="esp-idf 5.1")
    assert not _verdicts(answer)
    assert any("No erratum here names esp-idf" in n for n in answer["notes"])


def test_a_bad_sdk_string(server):
    with pytest.raises(ToolError, match="give the SDK and its version"):
        asyncio.run(server.call_tool("check_before_coding", {"chip": "ESP32", "peripheral": "can", "sdk": "latest"}))


@pytest.mark.parametrize(("text", "names", "version"), [
    ("ESP-IDF v5.1.2", ("esp-idf",), (5, 1, 2)),
    ("idf 5.3", ("esp-idf",), (5, 3)),
    ("nrfx@3.4.0", ("nrfx", "nrf-mdk"), (3, 4, 0)),
])
def test_parse(text, names, version):
    assert sdk.parse(text)[:2] == (names, version)
