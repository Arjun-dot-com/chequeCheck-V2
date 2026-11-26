"""Per-group evaluation settings: date window switch + capture metadata in reports."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import yaml

from cv_core.extraction import date_window_for
from eval.groups import GroupSettings, load_group_settings, settings_for
from eval.run_eval import render_markdown

REPO = Path(__file__).resolve().parents[1]


def test_printout_group_runs_with_window_off() -> None:
    s = settings_for("printout")
    assert s.date_window is False and s.window_reference == "none"
    assert s.capture == "Adobe Scan for Android, auto-crop + enhancement, ~130–170 DPI, few writers"
    # whatever clock is offered (e.g. one derived from a GT date), an OFF window never uses it
    gt_derived_clock = dt.date(2041, 5, 3) + dt.timedelta(days=10)
    assert s.extract_kwargs(gt_derived_clock) == {"date_window": False, "reference_date": None}


def test_synthetic_group_keeps_eval_clock_window() -> None:
    s = settings_for("synthetic")
    assert s.date_window is True and s.window_reference == "eval_clock"
    clock = dt.date(2026, 11, 25)
    assert s.extract_kwargs(clock) == {"date_window": True, "reference_date": clock}


def test_every_configured_group_has_settings() -> None:
    cfg = yaml.safe_load((REPO / "config" / "eval.yaml").read_text(encoding="utf-8"))
    assert set(load_group_settings()) == set(cfg["groups"])


def test_inconsistent_settings_rejected() -> None:
    with pytest.raises(ValueError):
        GroupSettings(group="x", date_window=True, window_reference="none")
    with pytest.raises(ValueError):
        GroupSettings(group="x", date_window=False, window_reference="eval_clock")


def test_extractor_window_switch() -> None:
    dcfg = {"window_months_before": 6, "window_months_after": 6}
    assert date_window_for(dcfg, dt.date(2026, 11, 25), enabled=False) is None
    assert date_window_for(dcfg, None, enabled=False) is None
    w = date_window_for(dcfg, dt.date(2026, 11, 25), enabled=True)
    assert w == (dt.date(2026, 5, 25), dt.date(2027, 5, 25))


def test_report_shows_capture_and_window() -> None:
    meta = {g: s.model_dump() for g, s in load_group_settings().items()}
    md = render_markdown({"name": "t", "pipelines": [], "eval_config_version": "x", "gt_files": [], "n_predictions": 0,
                          "groups": {"printout": None}, "group_meta": meta, "notes": []})
    assert "Adobe Scan for Android" in md and "date plausibility window while reading: **off**" in md
