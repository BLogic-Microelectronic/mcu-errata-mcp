"""The mcu-errata-mcp MCP server.

The core registers list_chips, get_errata and get_workaround; extensions (such
as the query layer) add their own tools through ``mcu_errata_mcp.extensions``.
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
from collections.abc import Callable, Iterable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .extensions import Extension, ExtensionResult, ToolRegistry, discover_extensions, load_extensions
from .loader import ErrataDataset, is_bundled_data, load_bundled_or, load_dataset
from .tools import make_core_tools

CORE_OWNER = "core"
CORE_TOOL_NAMES = ("list_chips", "get_errata", "get_workaround")

INSTRUCTIONS = (
    "mcu-errata-mcp lists known silicon errata (vendor-acknowledged hardware bugs) for "
    "microcontrollers. Before writing code for a peripheral, ask for the errata of the "
    "exact chip and, if known, its silicon revision, and apply the workarounds. Every "
    "answer cites its source document; values listed under unverified_fields are uncertain."
)


def _package_version() -> str:
    """The installed mcu-errata-mcp version, sent to clients as serverInfo.version."""
    try:
        return version("mcu-errata-mcp")
    except PackageNotFoundError:  # running from a source tree that is not installed
        return "0+unknown"


def build_server(
    dataset: ErrataDataset | None = None,
    *,
    extensions: Iterable[tuple[str, Callable[[], Extension]]] | None = None,
) -> tuple[MCPServer, list[ExtensionResult]]:
    """Create the server with core tools and extensions registered.

    ``extensions`` defaults to every entry point in the ``mcu_errata_mcp.extensions``
    group. Pass ``[]`` for none, or ``[("name", lambda: register)]`` in tests.
    """
    ds = dataset if dataset is not None else load_dataset()
    server = MCPServer(name="mcu-errata-mcp", version=_package_version(), instructions=INSTRUCTIONS)
    registry = ToolRegistry(server)
    _register_core_tools(registry, ds)
    exts = discover_extensions() if extensions is None else list(extensions)
    results = load_extensions(registry, ds, exts)
    return server, results


def _register_core_tools(registry: ToolRegistry, dataset: ErrataDataset) -> None:
    for name, fn in make_core_tools(dataset).items():
        registry.add(CORE_OWNER, fn, name=name)


class DeferredDataset:
    """The bundled data set, loaded in a background thread from start-up.

    The server answers ``initialize`` and ``tools/list`` without the data; the
    first tool call that needs it waits for the load to finish (about a second
    from the wheel). Every attribute is the loaded ErrataDataset's. Only the
    bundled data is loaded this way: it is checked in CI on every change, so
    the load cannot fail on a data problem, while a data directory of your own
    is loaded and checked in full before the server starts.
    """

    def __init__(self, load: Callable[[], ErrataDataset]):
        self._done = threading.Event()
        self._dataset: ErrataDataset | None = None
        self._error: BaseException | None = None

        def run() -> None:
            try:
                self._dataset = load()
            except BaseException as exc:  # re-raised in the tool call that needs the data
                self._error = exc
            finally:
                self._done.set()

        threading.Thread(target=run, name="mcu-errata-mcp-load", daemon=True).start()

    def loaded(self) -> ErrataDataset:
        self._done.wait()
        if self._error is not None:
            raise self._error
        assert self._dataset is not None
        return self._dataset

    def __getattr__(self, name: str):
        return getattr(self.loaded(), name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcu-errata-mcp", description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, help="data directory (default: bundled data)")
    parser.add_argument("--no-extensions", action="store_true", help="load core tools only")
    args = parser.parse_args(argv)

    # stdout carries the MCP protocol; logs go to stderr.
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s")
    # The bundled data is schema-checked in CI on every change, so the server
    # skips that step for it and loads it in the background while the client
    # connects; a data directory of your own is checked in full before start.
    dataset: ErrataDataset
    if is_bundled_data(args.data_dir):
        dataset = DeferredDataset(lambda: load_bundled_or(args.data_dir))  # type: ignore[assignment]
    else:
        dataset = load_bundled_or(args.data_dir)
    server, _ = build_server(dataset, extensions=[] if args.no_extensions else None)
    server.run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
