"""The monthly manual Nordic check: its record file and when it is due."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("manual_check_due", ROOT / "importers/nordic/manual_check_due.py")
mod = importlib.util.module_from_spec(_spec)
sys.modules["manual_check_due"] = mod
_spec.loader.exec_module(mod)


def test_the_record_in_the_repository_is_well_formed():
    mod.load()  # raises on a malformed entry


def test_due_without_a_check_and_after_35_days():
    assert mod.due([], dt.date(2027, 1, 1))[0]
    checks = [{"date": dt.date(2027, 1, 4), "result": "current", "documents": 23}]
    assert not mod.due(checks, dt.date(2027, 2, 8))[0]
    assert mod.due(checks, dt.date(2027, 2, 9))[0]


def test_bad_entries_are_refused(tmp_path):
    p = tmp_path / "r.yaml"
    p.write_text("checks:\n- {date: 2027-01-04, result: fine, documents: 23}\n")
    with pytest.raises(ValueError):
        mod.load(p)
    p.write_text("checks:\n- {date: 2027-01-04, result: current, documents: 23}\n"
                 "- {date: 2027-02-01, result: current, documents: 23}\n")
    with pytest.raises(ValueError):
        mod.load(p)


def test_main_exit_code(tmp_path, capsys):
    p = tmp_path / "r.yaml"
    p.write_text("checks:\n- {date: 2027-01-04, result: current, documents: 23}\n")
    assert mod.main(["--record", str(p), "--today", "2027-01-20"]) == 0
    assert mod.main(["--record", str(p), "--today", "2027-03-01"]) == 1
    assert "due" in capsys.readouterr().out
