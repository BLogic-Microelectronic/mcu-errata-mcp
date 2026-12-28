"""The README's relative links become GitHub addresses in the built package."""

from pathlib import Path

from mcu_errata_mcp.core.pypi_readme import is_relative, pypi_readme, relative_links

ROOT = Path(__file__).resolve().parents[2]
REPO = "BLogic-Microelectronic/mcu-errata-mcp"
BLOB = f"https://github.com/{REPO}/blob/v1.0.0"


def _rw(text: str) -> str:
    return pypi_readme(text, repo=REPO, ref="v1.0.0")


def test_file_link_goes_to_blob_at_the_tag():
    assert _rw("See [coverage](docs/COVERAGE.md).") == f"See [coverage]({BLOB}/docs/COVERAGE.md)."


def test_fragment_and_dot_segments_are_kept_and_cleaned():
    assert _rw("[a](./schema/README.md#fields)") == f"[a]({BLOB}/schema/README.md#fields)"


def test_directory_link_goes_to_tree():
    assert _rw("[w](.github/workflows/)") == (
        f"[w](https://github.com/{REPO}/tree/v1.0.0/.github/workflows/)"
    )


def test_images_go_to_the_raw_file():
    raw = f"https://raw.githubusercontent.com/{REPO}/v1.0.0/docs/assets/banner.svg"
    assert _rw('<img src="docs/assets/banner.svg" width="860">') == f'<img src="{raw}" width="860">'
    assert _rw("![b](docs/assets/banner.svg)") == f"![b]({raw})"


def test_html_href_and_reference_definitions():
    assert _rw('<a href="LICENSE">x</a>') == f'<a href="{BLOB}/LICENSE">x</a>'
    assert _rw("[lic]: data/LICENSE\n") == f"[lic]: {BLOB}/data/LICENSE\n"


def test_link_text_across_lines_and_titles():
    text = '[the schema\nnotes](schema/README.md "Schema")'
    assert _rw(text) == f'[the schema\nnotes]({BLOB}/schema/README.md "Schema")'


def test_absolute_anchor_and_code_block_links_are_left():
    text = (
        "[site](https://example.org/x) [top](#quick-start) [m](mailto:a@b)\n"
        "```\n[not a link](docs/COVERAGE.md)\n```\n"
    )
    assert _rw(text) == text
    assert relative_links(text) == []


def test_is_relative():
    assert is_relative("docs/COVERAGE.md")
    assert not is_relative("#tools")
    assert not is_relative("https://pypi.org")
    assert not is_relative("//cdn.example.org/a.png")
    assert not is_relative("")


def test_the_repository_readme_keeps_no_relative_link():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert relative_links(readme), "the README has relative links to rewrite"
    out = _rw(readme)
    assert relative_links(out) == []
    # Nothing but the link targets changes.
    assert out.count("\n") == readme.count("\n")
    assert "https://raw.githubusercontent.com/" in out
