"""Common reader interface: ReadResult, candidates, thresholds -> state.

A reader never invents confidence: ``confidence`` is a model score in [0, 1]
(or None), and ``state`` is ``confident`` only when a threshold exists for the
field (from calibration) and the confidence reaches it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

FieldState = Literal["confident", "uncertain", "not_detected", "unsupported"]
# human_review = value entered by a reviewer; cross_field_corroboration = confirmed by an independent confident field
Calibration = Literal["none", "synthetic_only", "calibrated", "human_review", "cross_field_corroboration"]
NormalisedValue = str | int | dict[str, str | None] | None

DEFAULT_THRESHOLDS = Path(__file__).resolve().parents[2] / "config" / "thresholds.yaml"
DEFAULT_READERS_CFG = Path(__file__).resolve().parents[2] / "config" / "readers.yaml"


class Candidate(BaseModel):
    text: str
    score: float | None = None  # model probability in [0, 1]
    parsed: NormalisedValue = None
    parse_error: str | None = None
    meta: dict[str, object] = Field(default_factory=dict)


class ReadResult(BaseModel):
    field: str
    raw_text: str | None = None
    value_normalised: NormalisedValue = None
    state: FieldState
    confidence: float | None = None
    calibration: Calibration = "none"
    candidates: list[Candidate] = Field(default_factory=list)
    model_ids: list[str] = Field(default_factory=list)
    provenance: list[dict] = Field(default_factory=list)  # ordered steps
    reasons: list[str] = Field(default_factory=list)
    evidence: list[dict] = Field(default_factory=list)  # e.g. payee_match, ifsc_lookup, second_opinion

    @field_validator("confidence")
    @classmethod
    def _prob(cls, v: float | None) -> float | None:
        if v is not None and not 0.0 <= v <= 1.0:
            raise ValueError("confidence must be a probability-like score in [0, 1]")
        return v

    @field_validator("value_normalised")
    @classmethod
    def _no_float_money(cls, v: NormalisedValue) -> NormalisedValue:
        if isinstance(v, float):
            raise ValueError("normalised values are never floats (money is int paise)")
        return v


class Thresholds(BaseModel):
    version: str
    calibration: Calibration = "none"
    target_accuracy: float = 0.99
    thresholds: dict[str, float | None] = Field(default_factory=dict)
    details: dict[str, dict] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path = DEFAULT_THRESHOLDS) -> "Thresholds":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if "version" not in data:
            raise ValueError(f"{path}: thresholds must carry a version")
        return cls(**data)

    def state_for(self, field: str, confidence: float | None, has_value: bool) -> tuple[FieldState, list[str]]:
        if not has_value:
            return "uncertain", ["no usable value"]
        t = self.thresholds.get(field)
        if confidence is None:
            return "uncertain", ["no model confidence"]
        if t is None:
            return "uncertain", [f"no calibrated threshold for {field} (calibration={self.calibration})"]
        if confidence >= t:
            return "confident", [f"confidence {confidence:.3f} >= threshold {t:.3f} ({self.calibration})"]
        return "uncertain", [f"confidence {confidence:.3f} < threshold {t:.3f} ({self.calibration})"]

    def calibration_for(self, field: str) -> Calibration:
        return self.calibration if self.thresholds.get(field) is not None else "none"


def load_readers_config(path: str | Path = DEFAULT_READERS_CFG) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if "version" not in cfg:
        raise ValueError(f"{path}: readers config must carry a version")
    return cfg


def not_detected(field: str, reason: str) -> ReadResult:
    return ReadResult(field=field, state="not_detected", reasons=[reason])


def finalize(result: ReadResult, thresholds: Thresholds) -> ReadResult:
    """Set state + calibration from thresholds (readers call this last)."""
    state, why = thresholds.state_for(result.field, result.confidence, result.value_normalised is not None)
    result.state = state
    result.calibration = thresholds.calibration_for(result.field)
    result.reasons.extend(why)
    return result
