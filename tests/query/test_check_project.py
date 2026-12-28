"""check_project reads the chip and peripherals from a project folder (fixtures in
tests/fixtures/projects/, two or more per format) and stays read-only and inside it."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest
from mcu_errata_mcp.core import build_server, load_dataset
from mcu_errata_mcp.query.project import MAX_FILE_BYTES, ProjectPathError, check_project

PROJECTS = Path(__file__).resolve().parents[1] / "fixtures" / "projects"


@pytest.fixture(scope="module")
def dataset():
    return load_dataset()


def _one(dataset, name):
    out = check_project(dataset, str(PROJECTS / name))
    assert out["status"] == "ok"
    return out["targets"]


def test_every_format_has_at_least_two_fixtures():
    kinds = {"stm32cubemx": 0, "platformio": 0, "esp-idf": 0, "zephyr": 0}
    ds = load_dataset()
    for folder in PROJECTS.iterdir():
        out = check_project(ds, str(folder))
        for fmt in {t["format"] for t in out["targets"]}:
            kinds[fmt] += 1
    assert all(n >= 2 for n in kinds.values()), kinds


def test_cubemx_ioc(dataset):
    (t,) = _one(dataset, "cubemx-f407")
    assert t["chip_name"] == "STM32F407VGTx"
    assert t["chip"]["family"] == "stm32f4"
    assert t["peripherals"] == ["adc", "clock", "i2c", "usart"]  # SYS and NVIC are not blocks
    assert t["errata"]["i2c"] > 0
    (t,) = _one(dataset, "cubemx-g474")
    assert t["chip"]["family"] == "stm32g4"
    assert {"can", "spi", "timer"} <= set(t["peripherals"])  # FDCAN1 -> can
    assert t["not_mapped"] == ["FREERTOS"]


def test_platformio(dataset):
    (t,) = _one(dataset, "pio-nucleo")
    assert t["chip_name"] == "stm32f401ret6" and t["chip"]["family"] == "stm32f4"
    s3, uno = _one(dataset, "pio-multi")
    assert s3["file"] == "platformio.ini [env:s3]" and s3["chip"]["family"] == "esp32s3"
    assert uno["chip"] is None and "uno" in uno["notes"][0]


def test_esp_idf(dataset):
    (t,) = _one(dataset, "idf-s3")
    assert t["chip"]["family"] == "esp32s3"
    assert t["peripherals"] == ["bluetooth", "psram"]  # "is not set" lines are off
    (t,) = _one(dataset, "idf-c3")
    assert t["file"] == "sdkconfig.defaults" and t["chip"]["family"] == "esp32c3"


def test_zephyr(dataset):
    (t,) = _one(dataset, "zephyr-nrf52840")
    assert t["chip_name"] == "nrf52840" and t["chip"]["family"] == "nrf52"
    assert {"i2c", "spi", "radio"} <= set(t["peripherals"])
    assert t["errata"]["radio"] > 0
    (t,) = _one(dataset, "zephyr-nrf5340")
    assert t["chip_name"] == "nrf5340_cpuapp" and t["chip"]["family"] == "nrf53"
    (t,) = _one(dataset, "zephyr-unbuilt")  # chip from the CMakeLists board, through the board list
    assert t["chip"]["family"] == "nrf53" and t["confidence"] == "inferred"
    assert t["peripherals"] == ["adc", "pwm"]


def test_unknown_format_is_unsupported(dataset):
    out = check_project(dataset, str(PROJECTS / "plain-make"))
    assert out == {
        "path": str(PROJECTS / "plain-make"),
        "status": "unsupported",
        "targets": [],
        "notes": [out["notes"][0]],
    }


def test_symlinks_are_not_followed(dataset, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.ioc").write_text("Mcu.UserName=STM32F407VGTx\nMcu.IP0=I2C1\n")
    project = tmp_path / "project"
    project.mkdir()
    (project / "linked.ioc").symlink_to(outside / "x.ioc")
    (project / "linked_dir").symlink_to(outside, target_is_directory=True)
    assert check_project(dataset, str(project))["status"] == "unsupported"
    with pytest.raises(ProjectPathError):
        check_project(dataset, str(tmp_path / "link"))  # missing
    (tmp_path / "link").symlink_to(project, target_is_directory=True)
    with pytest.raises(ProjectPathError):
        check_project(dataset, str(tmp_path / "link"))


def test_big_files_and_skipped_folders_are_not_read(dataset, tmp_path):
    (tmp_path / "big.ioc").write_text("Mcu.UserName=STM32F407VGTx\n" + "#" * MAX_FILE_BYTES)
    (tmp_path / ".pio").mkdir()
    (tmp_path / ".pio" / "platformio.ini").write_text("[env:x]\nboard_build.mcu = esp32\n")
    assert check_project(dataset, str(tmp_path))["status"] == "unsupported"


def test_nothing_is_written(dataset, tmp_path):
    import shutil

    shutil.copytree(PROJECTS / "zephyr-nrf52840", tmp_path / "p")
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (tmp_path / "p").rglob("*") if p.is_file()}
    check_project(dataset, str(tmp_path / "p"))
    after = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (tmp_path / "p").rglob("*") if p.is_file()}
    assert before == after


def test_tool_over_mcp(dataset):
    server, _ = build_server(dataset)
    result = asyncio.run(server.call_tool("check_project", {"path": str(PROJECTS / "cubemx-f407")}))
    assert not result.is_error
    assert result.structured_content == json.loads(result.content[0].text)
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="not a folder"):
        asyncio.run(server.call_tool("check_project", {"path": str(PROJECTS / "nope")}))


def test_a_board_alone_names_its_chip(dataset):
    (t,) = _one(dataset, "pio-board-only")
    assert t["board"] == "nucleo_l476rg" and t["chip"]["family"] == "stm32l4"
    assert "platform-ststm32/blob/" in t["notes"][0]
    (t,) = _one(dataset, "zephyr-board")
    assert t["board"] == "nrf52840dk/nrf52840" and t["chip"]["part_numbers"] == ["nRF52840"]
    assert t["errata"].get("i2c")


def test_where_and_how_sure(dataset):
    (t,) = _one(dataset, "cubemx-f407")
    assert t["found_at"] == "f407-i2c.ioc:13" and t["confidence"] == "exact"
    (t,) = _one(dataset, "pio-board-only")
    assert t["found_at"] == "platformio.ini:4" and t["confidence"] == "inferred"
    (t,) = _one(dataset, "zephyr-board")
    assert t["found_at"] == "CMakeLists.txt:2"


def test_esp_idf_minimum_revision_leaves_out_older_errata(dataset):
    (t,) = _one(dataset, "idf-esp32-rev3")
    assert t["silicon_revision"] == "v3.0"
    assert any("CONFIG_ESP_REV_MIN_FULL=300" in n for n in t["notes"])
    from mcu_errata_mcp.core.resolve import resolve_chip
    from mcu_errata_mcp.query.project import _from

    info = resolve_chip(dataset, "esp32")
    core = dataset.records_for_chip(info, peripheral="core")
    kept = [r for r in core if _from(r, info, 3)]  # v3.0 is the fourth revision
    assert 0 < len(kept) < len(core)
    assert all(set(r.affected_silicon_revisions) & {"v3.0", "v3.1"} for r in kept)


def test_devicetree_nodes_that_are_okay(dataset):
    (t,) = _one(dataset, "zephyr-overlay")
    assert "i2c" in t["peripherals"] and "spi" in t["peripherals"]
    assert "usart" not in t["peripherals"]


def test_high_impact_errata_are_named(dataset):
    (t,) = _one(dataset, "zephyr-nrf52840")
    assert t["high_impact"]
    for errata_id in t["high_impact"]:
        r = dataset.get_record(errata_id)
        assert r.impact.value in ("data_corruption", "hang_or_reset", "security", "hardware_damage")


# --- Review of main e4cdbe9e, item 5: project files read in full -------------


def _single(answer):
    (t,) = answer["targets"]
    return t


def test_platformio_extends_variables_and_inline_comments(dataset, tmp_path):
    (tmp_path / "platformio.ini").write_text(
        "[common]\nboard_name = nucleo_f401re\n\n"
        "[env:base]\nplatform = ststm32\nboard = ${common.board_name}\n\n"
        "[env:debug]\nextends = env:base\nbuild_type = debug\n\n"
        "[env:other]\nboard = nucleo_f401re ; my board\n"
    )
    answer = check_project(dataset, str(tmp_path))
    boards = {t["file"]: t.get("board") for t in answer["targets"]}
    assert boards == {
        "platformio.ini [env:base]": "nucleo_f401re",
        "platformio.ini [env:debug]": "nucleo_f401re",
        "platformio.ini [env:other]": "nucleo_f401re",
    }
    assert all(t["chip"]["family"] == "stm32f4" for t in answer["targets"])


def test_nrf_connect_sysbuild_config_is_read(dataset, tmp_path):
    (tmp_path / "prj.conf").write_text("CONFIG_I2C=y\n")
    for image, soc in (("mcuboot", "nrf52840"), (tmp_path.name, "nrf52840")):
        z = tmp_path / "build" / image / "zephyr"
        z.mkdir(parents=True)
        (z / ".config").write_text(f'CONFIG_SOC="{soc}"\nCONFIG_I2C=y\n')
    t = _single(check_project(dataset, str(tmp_path)))
    assert t["chip"]["family"].startswith("nrf52")
    assert t["found_at"].startswith(f"build/{tmp_path.name}/zephyr/.config")


def test_nrf_connect_sysbuild_with_another_app_folder_name(dataset, tmp_path):
    (tmp_path / "prj.conf").write_text("CONFIG_I2C=y\n")
    for image in ("mcuboot", "my_app"):
        z = tmp_path / "build" / image / "zephyr"
        z.mkdir(parents=True)
        (z / ".config").write_text('CONFIG_SOC="nrf52840"\n')
    assert _single(check_project(dataset, str(tmp_path)))["found_at"].startswith("build/my_app/")


@pytest.mark.parametrize(
    "value,expected", [("3", "v0.3"), ("101", "v1.1"), ("0", "v0.0"), ("100", "v1.1")]
)
def test_esp_rev_min_full_below_100_is_read_as_mxx(dataset, tmp_path, value, expected):
    (tmp_path / "sdkconfig").write_text(
        f'CONFIG_IDF_TARGET="esp32c3"\nCONFIG_ESP_REV_MIN_FULL={value}\n'
    )
    t = _single(check_project(dataset, str(tmp_path)))
    assert not any("ambiguous" in n for n in t.get("notes", []))
    # 100 is v1.0, which ESP32-C3 does not have: the lowest revision after it counts.
    assert t["silicon_revision"] == expected


def test_managed_components_are_not_the_users_project(dataset, tmp_path):
    (tmp_path / "sdkconfig").write_text('CONFIG_IDF_TARGET="esp32s3"\n')
    example = tmp_path / "managed_components" / "espressif__led_strip" / "examples" / "demo"
    example.mkdir(parents=True)
    (example / "sdkconfig.defaults").write_text('CONFIG_IDF_TARGET="esp32"\n')
    files = [t["file"] for t in check_project(dataset, str(tmp_path))["targets"]]
    assert files == ["sdkconfig"]


def test_the_entry_limit_is_said(dataset, tmp_path, monkeypatch):
    import mcu_errata_mcp.query.project as project

    monkeypatch.setattr(project, "MAX_ENTRIES", 5)
    for i in range(10):
        (tmp_path / f"f{i}.txt").write_text("")
    answer = check_project(dataset, str(tmp_path))
    assert answer["status"] == "unsupported"
    assert any("reading stopped there" in n for n in answer["notes"])
@pytest.mark.parametrize("target,chip", [("esp32", "ESP32"), ("esp32s3", "ESP32-S3")])
def test_a_project_counts_errata_tagged_with_its_peripheral(dataset, tmp_path, target, chip):
    """Review of main e4cdbe9e, item 3: CONFIG_SPIRAM turns on psram, and the
    ESP32 psram errata are cache and core errata tagged "psram". check_project
    and the GitHub Action must count them, as check_before_coding does."""
    from mcu_errata_mcp.query import check_cli, make_query_tools

    (tmp_path / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.16)\n"
        "include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(x)\n"
    )
    (tmp_path / "sdkconfig").write_text(f'CONFIG_IDF_TARGET="{target}"\nCONFIG_SPIRAM=y\n')
    tools = make_query_tools(dataset)
    expected = {e["id"] for e in tools["check_before_coding"](chip, "psram")["errata"]}
    assert expected
    answer = tools["check_project"](str(tmp_path))
    (t,) = answer["targets"]
    assert t["errata"]["psram"] == len(expected)
    listed = {r.id for _, p, rs in check_cli.listed(answer, dataset) if p == "psram" for r in rs}
    assert listed == expected


@pytest.mark.parametrize("size", [20_000, 900_000])
def test_a_large_odd_overlay_is_read_quickly(dataset, tmp_path, size):
    """Review of main e4cdbe9e, item 8: an .overlay of one long word took 13 s
    at 20 KB and did not finish in a minute at 900 KB."""
    import time

    (tmp_path / "prj.conf").write_text("CONFIG_I2C=y\n")
    (tmp_path / "app.overlay").write_text("a" * size)
    start = time.monotonic()
    check_project(dataset, str(tmp_path))
    assert time.monotonic() - start < 5


def test_devicetree_reader_finds_labels_and_okay_nodes():
    from mcu_errata_mcp.query.project import _dt_nodes

    text = '/ { soc { i2c1: i2c@40003000 { status = "okay"; sub { x = <1>; }; }; }; };\n&uart0 { status = "okay"; };'
    nodes = dict(_dt_nodes(text))
    assert 'status = "okay"' in nodes["i2c1"] and "x = <1>" not in nodes["i2c1"]
    assert 'status = "okay"' in nodes["&uart0"]
