"""Human annotation store (Phase 6) - append-only JSONL, kept apart from the dataset's source metadata.

    datasets/<dataset>/annotations/human/annotations.jsonl     (git-ignored with the rest of datasets/)

One record per human decision. Source files (labels.csv, DATA.xlsx, boxes.json) are never modified. The latest record
for (sample, kind, field) wins; earlier ones are kept as history. Records always name a person: assistant / model /
automatic identities are refused, so nothing machine-made can enter this store as "human" ground truth.

Record: {record_id, dataset, sample_id, kind: "box"|"text", field, value, status, annotator, created_at, tool,
         suggestion: {value, source} | null}
status: accepted   - the shown suggestion is correct as is
        corrected  - the annotator entered a different value
        absent     - the field is not on the leaf (e.g. no date written, unsigned)
        unreadable - present but cannot be read/located with confidence
"""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from pathlib import Path
from typing import Any

from dataio.schema import HUMAN_STATUSES

REPO = Path(__file__).resolve().parents[1]
TOOL_VERSION = "dataio.annotate-1.0.0"
KINDS = ("box", "text")
_MACHINE = re.compile(r"assistant|claude|\bai\b|auto|model|bot|script|generated", re.I)


def store_path(dataset: str) -> Path:
    return REPO / "datasets" / dataset / "annotations" / "human" / "annotations.jsonl"


def validate_annotator(name: str) -> str:
    n = (name or "").strip()
    if len(n) < 2:
        raise ValueError("annotator identity is required (e.g. your name or staff id)")
    if _MACHINE.search(n):
        raise ValueError(f"{n!r} looks like a machine identity; the human store only accepts people")
    return n


def make_record(*, dataset: str, sample_id: str, kind: str, field: str, value: Any, status: str, annotator: str,
                suggestion: dict | None = None) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    if status not in HUMAN_STATUSES:
        raise ValueError(f"status must be one of {HUMAN_STATUSES}")
    if status in ("accepted", "corrected") and value in (None, "", []):
        raise ValueError(f"status {status!r} needs a value")
    if status in ("absent", "unreadable"):
        value = None
    if kind == "box" and value is not None:
        if len(value) != 4 or not (value[0] < value[2] and value[1] < value[3]):
            raise ValueError(f"box must be [x1, y1, x2, y2] with x1<x2, y1<y2: {value}")
        value = [round(float(v), 1) for v in value]
    if status == "accepted" and suggestion is not None and value != suggestion.get("value"):
        raise ValueError("'accepted' means the suggestion unchanged; use 'corrected' for a different value")
    return {"record_id": uuid.uuid4().hex, "dataset": dataset, "sample_id": sample_id, "kind": kind, "field": field,
            "value": value, "status": status, "annotator": validate_annotator(annotator),
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "tool": TOOL_VERSION,
            "suggestion": suggestion}


class AnnotationStore:
    def __init__(self, dataset: str, path: Path | None = None) -> None:
        self.dataset = dataset
        self.path = path or store_path(dataset)

    def records(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def append(self, rec: dict) -> dict:
        if rec.get("dataset") != self.dataset:
            raise ValueError("record belongs to another dataset")
        validate_annotator(rec.get("annotator", ""))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def latest(self) -> dict[tuple[str, str, str], dict]:
        """(sample_id, kind, field) -> most recent record."""
        out: dict[tuple[str, str, str], dict] = {}
        for r in self.records():  # file order is append order
            out[(r["sample_id"], r["kind"], r["field"])] = r
        return out
