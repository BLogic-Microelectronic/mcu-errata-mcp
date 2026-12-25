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
    assert "Silicon errata to check" in summary.read_text()


def test_an_unsupported_folder_says_so(capsys):
    assert check_cli.main([str(PROJECTS / "plain-make"), "--fail-on", "errata"]) == 0
    assert "status" not in capsys.readouterr().out.splitlines()[0]
