"""Package layout for mcu-errata-mcp.

The repository keeps code in ``src/core`` and ``src/query`` (each has its own
owner). Both are shipped as sub-packages of the ``mcu_errata_mcp`` namespace
package. The JSON Schemas and the YAML data are shipped inside the wheel as
``mcu_errata_mcp._schema`` and ``mcu_errata_mcp._data`` so an installed server works
without a checkout.

``src/query`` is optional here so the package still builds on branches where
that directory does not exist yet.

The build also writes ``mcu_errata_mcp/_data/index.json.gz``, the parsed data
files as compressed JSON, so the installed server starts without parsing YAML
(see ``src/core/index.py``; the loader checks each entry against its file).

The long description is the README with its relative links made into GitHub
addresses at the release tag, since PyPI has none of the repository's other
files (see ``src/core/pypi_readme.py``). The tag is ``MCU_ERRATA_MCP_REF`` when
set (the publish workflow sets it to the release tag), else ``v<version>``.
"""

import importlib.util
import os
import tomllib
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).parent
REPO = "BLogic-Microelectronic/mcu-errata-mcp"


def _load(name):
    """A module from src/core, loaded by path (the package is not installed yet)."""
    spec = importlib.util.spec_from_file_location(
        f"_mcu_errata_mcp_{name}", ROOT / "src" / "core" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _long_description():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    ref = os.environ.get("MCU_ERRATA_MCP_REF") or f"v{version}"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    return _load("pypi_readme").pypi_readme(readme, repo=REPO, ref=ref)

package_dir = {
    "mcu_errata_mcp.core": "src/core",
    "mcu_errata_mcp._schema": "schema",
    "mcu_errata_mcp._data": "data",
}
if (ROOT / "src" / "query").is_dir():
    package_dir["mcu_errata_mcp.query"] = "src/query"



class build_py_with_index(build_py):
    """build_py, then the data index next to the copied data files."""

    def run(self):
        super().run()
        index = _load("index")
        data_out = Path(self.build_lib) / "mcu_errata_mcp" / "_data"
        index.build_index(data_out)


setup(
    cmdclass={"build_py": build_py_with_index},
    long_description=_long_description(),
    long_description_content_type="text/markdown",
    packages=sorted(package_dir),
    package_dir=package_dir,
    package_data={
        "mcu_errata_mcp._schema": ["*.json", "*.yaml"],
        "mcu_errata_mcp._data": ["LICENSE", "**/*.yaml"],
    },
    include_package_data=False,
)
