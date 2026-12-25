"""The server stays within its budget: tools/list and list_chips small, start-up fast.

Token counts are estimated at 4 characters per token of compact JSON text, the
estimate the other size tests in this repository use. The budget:

- tools/list (every tool, the query extension included): at most 2,500 tokens;
- one list_chips page: at most 3,000 tokens (tests/core/test_list_chips_paging.py);
- initialize from an installed wheel: under 2 seconds.

The start-up test needs a Python with the wheel installed, named in
MCU_ERRATA_MCP_WHEEL_PYTHON; CI's "Performance budget" job builds the wheel and
sets it. Without it the test is skipped.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time

import pytest
from mcu_errata_mcp.core import build_server, load_dataset

CHARS_PER_TOKEN = 4
TOOLS_LIST_TOKENS = 2_500
STARTUP_SECONDS = 2.0


def test_tools_list_within_budget():
    server, results = build_server(load_dataset())
    assert results and all(r.ok for r in results), results
    listed = [t.model_dump(exclude_none=True, by_alias=True) for t in asyncio.run(server.list_tools())]
    size = len(json.dumps(listed, ensure_ascii=False, separators=(",", ":")))
    assert size <= TOOLS_LIST_TOKENS * CHARS_PER_TOKEN, size


async def _initialize_seconds(python: str) -> float:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    with tempfile.TemporaryDirectory() as cwd:  # not the checkout, so the wheel is imported
        params = StdioServerParameters(
            command=python, args=["-m", "mcu_errata_mcp.core.server"], cwd=cwd
        )
        start = time.monotonic()
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            return time.monotonic() - start


@pytest.mark.skipif(
    not os.environ.get("MCU_ERRATA_MCP_WHEEL_PYTHON"),
    reason="set MCU_ERRATA_MCP_WHEEL_PYTHON to a Python with the wheel installed",
)
def test_initialize_from_the_wheel_is_fast():
    python = os.environ["MCU_ERRATA_MCP_WHEEL_PYTHON"]
    # The best of three runs, so one slow start on a busy runner does not fail it.
    best = min(asyncio.run(_initialize_seconds(python)) for _ in range(3))
    assert best < STARTUP_SECONDS, f"initialize took {best:.2f} s"
