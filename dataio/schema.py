"""Common sample schema. Every label carries its provenance so generated, derived, assistant-made and human labels are
never confused with one another."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# Where a label came from, strongest first:
#   generator          - synthetic renderer; exact by construction
#   human              - a named person entered or verified it in the annotation store
#   source_metadata    - shipped with the dataset (e.g. IDRBT DATA.xlsx, printout labels.csv)
#   derived_rule       - computed from source metadata by a documented rule (e.g. IDRBT combined amount)
#   assistant_transcribed - read off the image by the AI assistant; visually checked, NOT human-verified
#   assistant_generated   - produced by an algorithm written by the assistant (e.g. IDRBT semi-automatic boxes)
Source = Literal["generator", "human", "source_metadata", "derived_rule", "assistant_transcribed", "assistant_generated"]
# accepted/corrected/absent/unreadable come from a human review; the others describe unreviewed labels
Status = Literal["exact", "unverified", "flagged", "accepted", "corrected", "absent", "unreadable"]
HUMAN_STATUSES = ("accepted", "corrected", "absent", "unreadable")


class Provenance(BaseModel):
    source: Source
    detail: str
    status: Status = "unverified"
    annotator: str | None = None
    created_at: str | None = None


class FieldTruth(BaseModel):
    field: str
    text: str | None = None  # transcription as written (None when unknown)
    value: Any = None  # normalised value: paise (int), ISO date (str), code (str) ...
    parts: dict[str, str] = Field(default_factory=dict)  # e.g. IDRBT per-writer text before alteration
    handwritten: bool | None = None
    scoring: Literal["exact", "tokens", "none"] = "exact"  # how an evaluator may use it
    provenance: Provenance


class BoxLabel(BaseModel):
    field: str
    box: list[float]  # x1, y1, x2, y2 in the ORIGINAL image's pixels
    provenance: Provenance


class Sample(BaseModel):
    sample_id: str  # unique across datasets: "<dataset>/<local id>"
    dataset: str
    dataset_version: str
    split: str
    image_path: str  # repo-relative
    cheque_format: str  # "cts2010" | "idrbt"
    layout: str | None = None  # e.g. "idrbt/axis", synthetic bank name
    groups: dict[str, str] = Field(default_factory=dict)  # leakage groups, e.g. writer ids, font pool
    annotation_schema: str  # which source schema the labels were mapped from
    fields: dict[str, FieldTruth] = Field(default_factory=dict)
    boxes: dict[str, list[BoxLabel]] = Field(default_factory=dict)  # several labels per field allowed (human first)
    notes: list[str] = Field(default_factory=list)

    def best_box(self, field: str, *, human_only: bool = False) -> BoxLabel | None:
        """Human-reviewed box first; ``absent`` reviews return None (the field is not on the leaf)."""
        labels = self.boxes.get(field, [])
        for b in labels:
            if b.provenance.source == "human":
                return None if b.provenance.status in ("absent", "unreadable") else b
        if human_only:
            return None
        return labels[0] if labels else None
