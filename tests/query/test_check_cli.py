"""mcu-errata-mcp-check: the CI report of the errata a project should check."""

from __future__ import annotations

from pathlib import Path

import pytest
from mcu_errata_mcp.query import check_cli

PROJECTS = Path(__file__).resolve().parents[1] / "fixtures" / "projects"


def test_markdown_lists_the_errata_of_enabled_peripherals(capsys):
    assert check_cli.main([str(PROJECTS / "cubemx-f407")]) == 0
    out = capsys.readouterr().out
    assert "STM32F407VGTx" in out
    assert "`st-stm32f4-i2c-data-valid-time-no-ovr`" in out
    assert "| Peripheral | Erratum |" in out


def test_fail_on_errata(capsys):
    assert check_cli.main([str(PROJECTS / "cubemx-f407"), "--fail-on", "errata"]) == 1


def test_github_format_writes_annotations_and_summary(tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert check_cli.main([str(PROJECTS / "pio-multi"), "--format", "github"]) == 0
    out = capsys.readouterr().out
    assert "::notice file=" in out and "platformio.ini,title=mcu-errata-mcp::esp32s3" in out
    assert "::warning file=" in out  # the uno board has no chip here
    assert "Silicon errata to check" in summary.read_text(encoding="utf-8")


def test_an_unsupported_folder_says_so(capsys):
    assert check_cli.main([str(PROJECTS / "plain-make"), "--fail-on", "errata"]) == 0
    assert "status" not in capsys.readouterr().out.splitlines()[0]


def test_comment_lists_high_impact_errata_most_severe_first(tmp_path, capsys):
    out = tmp_path / "comment.md"
    assert check_cli.main([str(PROJECTS / "zephyr-nrf52840"), "--comment", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert text.startswith(check_cli.COMMENT_MARKER)
    levels = [line.split("**")[1] for line in text.splitlines() if line.startswith("- **")]
    assert levels and all(level in check_cli.HIGH_IMPACT for level in levels)
    order = [check_cli.SEVERITY.index(level) for level in levels]
    assert order == sorted(order)
    assert len(text) < 60_000  # a GitHub comment holds 65,536 characters


def test_default_warns_on_high_impact_errata(capsys):
    assert check_cli.main([str(PROJECTS / "zephyr-nrf52840"), "--format", "github"]) == 0
    assert "title=mcu-errata-mcp high-impact errata::" in capsys.readouterr().out


@pytest.mark.parametrize("level", ["hardware_damage", "hang_or_reset", "cosmetic"])
def test_fail_on_an_impact_level_counts_that_level_and_worse(level):
    from mcu_errata_mcp.core.loader import load_bundled_or
    from mcu_errata_mcp.query.project import check_project

    ds = load_bundled_or()
    answer = check_project(ds, str(PROJECTS / "zephyr-nrf52840"))
    groups = check_cli.listed(answer, ds)
    levels = set(check_cli.SEVERITY[: check_cli.SEVERITY.index(level) + 1])
    expected = sum(1 for _, _, rs in groups for r in rs if r.impact is not None and r.impact.value in levels)
    assert check_cli.failing(answer, ds, level) == expected
    assert check_cli.main([str(PROJECTS / "zephyr-nrf52840"), "--fail-on", level]) == (1 if expected else 0)


def test_action_inputs_reach_the_script_as_environment():
    import yaml

    action = yaml.safe_load((Path(__file__).resolve().parents[2] / "check" / "action.yml").read_text(encoding="utf-8"))
    assert set(action["inputs"]) == {"path", "fail-on", "comment", "github-token"}
    for step in action["runs"]["steps"]:
        assert "${{ inputs." not in step.get("run", "")


def test_comment_counts_errata_whose_impact_is_not_stated(tmp_path):
    """Review of main e4cdbe9e, item 2: a target whose errata mostly have no
    stated impact must not read as free of high-impact errata."""
    from mcu_errata_mcp.core.loader import load_bundled_or
    from mcu_errata_mcp.query.project import check_project

    ds = load_bundled_or()
    project = PROJECTS / "cubemx-c031"
    answer = check_project(ds, str(project))
    blank = sum(1 for _, _, rs in check_cli.listed(answer, ds) for r in rs if r.impact is None)
    assert blank, "the C031 fixture should list errata with no stated impact"
    out = tmp_path / "comment.md"
    check_cli.main([str(project), "--comment", str(out)])
    text = out.read_text(encoding="utf-8")
    assert f"{blank} of them have no impact stated" in text
    assert "is high-impact." not in text


def test_stm32c031_usart_data_corruption_fails_fail_on():
    # ES0568 says these USART errata corrupt received data; with the impact
    # filled in from the sheet, --fail-on data_corruption now fails.
    assert check_cli.main([str(PROJECTS / "cubemx-c031"), "--fail-on", "data_corruption"]) == 1
