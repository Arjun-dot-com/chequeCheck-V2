"""Prediction schema (one line of preds.jsonl) with field state + provenance.

Rules encoded here:
* every field has a ``state``: confident | uncertain | not_detected | unsupported
* ``confidence`` must come from a model score (or be None); ``calibrated`` says
  whether it was calibrated on held-out data (False / "synthetic_only" / True)
* money in ``normalised`` is integer paise.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

FieldState = Literal["confident", "uncertain", "not_detected", "unsupported"]
Calibration = Literal[False, True, "synthetic_only"]
PRED_SCHEMA_VERSION = "pred-1.0.0"


class ModelRef(BaseModel):
    model_id: str
    version: str | None = None
    sha256: str | None = None


class Candidate(BaseModel):
    text: str
    score: float | None = None  # model score (e.g. sequence log-prob); None if the model gives none


class Provenance(BaseModel):
    input_image_sha256: str | None = None
    preprocessing: list[dict] = Field(default_factory=list)  # [{"step": ..., "params": {...}}]
    crop_box: list[float] | None = None  # xyxy in input-image px
    crop_sha256: str | None = None
    detector: ModelRef | None = None
    detector_score: float | None = None
    recogniser: ModelRef | None = None
    raw_output: str | None = None
    top_k: list[Candidate] = Field(default_factory=list)
    normalisation: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FieldPrediction(BaseModel):
    state: FieldState
    value: str | None = None
    normalised: dict[str, str | int | None] = Field(default_factory=dict)
    confidence: float | None = None
    calibrated: Calibration = False
    provenance: Provenance = Field(default_factory=Provenance)

    @model_validator(mode="after")
    def _check(self) -> "FieldPrediction":
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1] (a probability-like model score)")
        if self.state in ("not_detected", "unsupported") and self.value:
            raise ValueError(f"state={self.state} must not carry a value")
        for k, v in self.normalised.items():
            if k.endswith("_paise") and v is not None and not isinstance(v, int):
                raise ValueError(f"{k} must be integer paise")
        return self


class ChequePrediction(BaseModel):
    schema_version: str = PRED_SCHEMA_VERSION
    image_id: str
    pipeline: str  # e.g. "v1-baseline"
    pipeline_version: str | None = None
    fields: dict[str, FieldPrediction]
    errors: list[str] = Field(default_factory=list)
