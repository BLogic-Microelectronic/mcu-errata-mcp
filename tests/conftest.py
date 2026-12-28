"""Shared test set-up: load the shipped data set once per test run.

About 40 test modules load ``data/`` in their own fixtures, and each load
(with the JSON Schema check) takes about two seconds. The data set is
read-only, so ``load_dataset`` on the shipped ``data/`` directory returns the
same object for the whole run. Any other directory (fixtures, temporary
copies) is loaded fresh every time, and so is every other loader function.
"""

from __future__ import annotations

import asyncio
import atexit
from pathlib import Path

from mcu_errata_mcp import core
from mcu_errata_mcp.core import loader

SHIPPED_DATA = (Path(__file__).resolve().parents[1] / "data").resolve()

_load_dataset = loader.load_dataset
_shipped: list[loader.ErrataDataset] = []


def _load_dataset_once(data_dir: str | Path | None = None) -> loader.ErrataDataset:
    root = Path(data_dir) if data_dir is not None else loader.default_data_dir()
    if root.resolve() != SHIPPED_DATA:
        return _load_dataset(data_dir)
    if not _shipped:
        _shipped.append(_load_dataset(data_dir))
    return _shipped[0]


loader.load_dataset = _load_dataset_once
core.load_dataset = _load_dataset_once


# Tests call asyncio.run once per tool call, thousands of times. Each run
# makes a new event loop, and on Windows each loop opens a loopback TCP socket
# pair; the closed ones wait in TIME_WAIT, and after some hundreds a new pair
# never connects, so the run hangs in socket.accept (seen on the Windows CI
# job). One loop for the whole run avoids that, on every platform.
_runner = asyncio.Runner()
atexit.register(_runner.close)
_asyncio_run = asyncio.run


def _run_on_one_loop(main, *, debug=None, loop_factory=None):
    if debug is not None or loop_factory is not None:
        return _asyncio_run(main, debug=debug, loop_factory=loop_factory)
    return _runner.run(main)


asyncio.run = _run_on_one_loop
