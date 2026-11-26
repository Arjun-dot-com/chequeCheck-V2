"""Per-evaluation-group run settings (config/eval.yaml -> group_settings).

The one behavioural switch today is the date plausibility window: for the printout group (writers used
arbitrary dates) it must be OFF, and an OFF window is never re-derived from anything - in particular not
from the ground-truth date.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

REPO = Path(__file__).resolve().parents[1]
DEFAULT_CFG = REPO / "config" / "eval.yaml"


class GroupSettings(BaseModel):
    model_config = ConfigDict(extra="allow")  # free-form metadata (source, notes) is kept and reported

    group: str
    date_window: bool = True
    window_reference: Literal["eval_clock", "today", "none"] = "eval_clock"
    capture: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "GroupSettings":
        if self.date_window and self.window_reference == "none":
            raise ValueError(f"group {self.group}: date_window on needs window_reference eval_clock|today")
        if not self.date_window and self.window_reference != "none":
            raise ValueError(f"group {self.group}: date_window off must have window_reference none")
        return self

    def extract_kwargs(self, eval_clock: dt.date | None) -> dict:
        """Keyword arguments for ChequeExtractor.extract / extract_file for a cheque of this group.

        ``eval_clock`` is only used when the window is on and referenced to the evaluation clock."""
        if not self.date_window:
            return {"date_window": False, "reference_date": None}
        if self.window_reference == "today":
            return {"date_window": True, "reference_date": dt.date.today()}
        return {"date_window": True, "reference_date": eval_clock}


def load_group_settings(cfg_path: Path = DEFAULT_CFG) -> dict[str, GroupSettings]:
    cfg = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8"))
    raw = cfg.get("group_settings") or {}
    return {g: GroupSettings(group=g, **(raw.get(g) or {})) for g in cfg["groups"]}


def settings_for(group: str, cfg_path: Path = DEFAULT_CFG) -> GroupSettings:
    s = load_group_settings(cfg_path)
    if group not in s:
        raise KeyError(f"unknown evaluation group {group!r}")
    return s[group]
