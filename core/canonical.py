"""Common (canonical) cheque field representation - one schema for every cheque format (Phase 4).

The readers keep producing ``ReadResult`` objects, stored in full (``FieldResult.provenance``) for every run. This module
builds a CANONICAL VIEW over them: the same 17 field names for CTS-2010 and IDRBT cheques, each with an explicit
status, raw and normalised values, box, genuine confidence (or None), source format, reader ids, timestamps and a
provenance chain back to the image, crop, detector, reader, normalisation steps and any human correction.

It is a VIEW, not a new storage format: existing records (including ones processed before this phase) are read without
migration, and existing API responses are unchanged. ``GET /cheques/{id}/canonical`` exposes it.

Status vocabulary (never confuse "missing" with "read"):
  confident / uncertain / not_detected / unsupported   - the reader states (unchanged meaning)
  not_applicable  - the field genuinely does not apply to this cheque (from config/canonical_fields.yaml)
  not_checked     - the field applies and could be read, but was not read for THIS cheque; ``reason`` says why
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from cv_core.readers.base import ReadResult

SCHEMA_VERSION = "canonical-cheque-1.0.0"
CONFIG = Path(__file__).resolve().parents[1] / "config" / "canonical_fields.yaml"

FieldStatus = Literal["confident", "uncertain", "not_detected", "unsupported", "not_applicable", "not_checked"]
CANONICAL_FIELDS: tuple[str, ...] = (
    "bank_name", "bank_branch", "ifsc", "account_number", "cheque_number", "micr_line", "micr_code", "payee",
    "amount_words", "amount_figures", "amount_paise", "date", "signatory_name", "signature_image", "crossing_status",
    "bearer_status", "alteration_regions",
)
# canonical field -> reader field it is read from (directly or derived)
SOURCE = {"bank_name": "bank_block", "bank_branch": "bank_block", "ifsc": "ifsc", "account_number": "account_number",
          "cheque_number": "micr_line", "micr_line": "micr_line", "micr_code": "micr_line", "payee": "payee",
          "amount_words": "amount_words", "amount_figures": "amount_figures", "date": "date", "signature_image": "signature"}
# fields no reader produces yet (capability gaps, not failures)
UNSUPPORTED = {
    "signatory_name": "no reader for the printed signatory name yet",
    "crossing_status": "no crossing-line detector yet (rule RL-04 reports not_checked)",
    "bearer_status": "no bearer-strike detector yet (rule RL-04 reports not_checked)",
    "alteration_regions": "no alteration/tampering detector yet (rule RL-03 reports not_checked)",
}


class Correction(BaseModel):
    by: str | None = None
    at: str | None = None
    reason: str | None = None
    previous_value: object | None = None
    previous_state: str | None = None
    previous_confidence: float | None = None
    run: int


class Provenance(BaseModel):
    image_sha256: str | None = None
    crop_sha256: str | None = None
    crop_path: str | None = None
    region_source: str | None = None          # detector | template_fallback | None
    detector: dict | None = None              # model ref + score + threshold, or template profile
    readers: list[str] = Field(default_factory=list)   # model ids of the recogniser(s)
    chosen_candidate_source: str | None = None # reading path of the chosen candidate (primary / secondary path)
    normalisation: list = Field(default_factory=list)  # parser / normalisation steps recorded by the reader
    steps: list[str] = Field(default_factory=list)     # names of every recorded processing step, in order
    corrections: list[Correction] = Field(default_factory=list)  # human corrections (original output kept)
    derived_from: list[str] = Field(default_factory=list)        # for derived fields


class CanonicalField(BaseModel):
    name: str
    status: FieldStatus
    raw_text: str | None = None               # recogniser output exactly as read (original spelling / amount text)
    value: object | None = None               # normalised value (money: int paise; date: ISO only after validation)
    box: list[float] | None = None            # in ORIGINAL image coordinates
    confidence: float | None = None           # model score in [0,1] if genuinely available, else None
    calibration: str = "none"
    source_format: str | None = None
    extracted_at: str | None = None
    reasons: list[str] = Field(default_factory=list)
    provenance: Provenance = Field(default_factory=Provenance)


class CanonicalCheque(BaseModel):
    schema_version: str = SCHEMA_VERSION
    cheque_id: str | None = None
    run: int = 0
    format: str | None = None                 # cts2010_synthetic | idrbt | unknown | None (not recorded)
    format_status: str | None = None
    mode: str | None = None
    image: dict = Field(default_factory=dict)
    fields: dict[str, CanonicalField]

    def field(self, name: str) -> CanonicalField:
        return self.fields[name]


# ------------------------------------------------------------------ helpers
def load_applicability(path: Path = CONFIG) -> dict[str, dict[str, str]]:
    """{format: {canonical_field: reason}} for fields that genuinely do not apply to a format."""
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {fmt: dict(v or {}) for fmt, v in (data.get("not_applicable") or {}).items()}


def _detect_step(rr: ReadResult) -> dict:
    return next((s for s in rr.provenance if s.get("step") == "detect"), {})


def _chosen(rr: ReadResult):  # noqa: ANN202
    return next((c for c in rr.candidates if c.text == rr.raw_text and c.parsed == rr.value_normalised), None)


def _provenance(rr: ReadResult, image_sha: str | None, run: int) -> Provenance:
    det = _detect_step(rr)
    ch = _chosen(rr)
    norm: list = []
    for st in rr.provenance:
        if st.get("step", "").endswith((".select", ".normalise")) or "normalisation" in st:
            norm.append(st)
    if ch is not None and ch.meta.get("normalisation"):
        norm.append({"step": "chosen_candidate.normalisation", "steps": ch.meta.get("normalisation")})
    if ch is not None and ch.meta.get("corrections"):
        norm.append({"step": "chosen_candidate.fuzzy_corrections", "corrections": ch.meta.get("corrections")})
    corrections = [Correction(by=s.get("by"), at=s.get("at"), reason=s.get("reason"), previous_value=s.get("previous_value"),
                              previous_state=s.get("previous_state"), previous_confidence=s.get("previous_confidence"), run=run)
                   for s in rr.provenance if s.get("step") == "human_correction"]
    detector = None
    if det:
        detector = {"source": det.get("source"), "model": det.get("detector"), "score": det.get("detector_score", det.get("detector_confidence")),
                    "threshold": det.get("threshold"), "profile_version": det.get("profile_version")}
    return Provenance(image_sha256=det.get("input_image_sha256") or image_sha, crop_sha256=det.get("crop_sha256") or None,
                      crop_path=det.get("crop_path"), region_source=det.get("source"), detector=detector, readers=list(rr.model_ids),
                      chosen_candidate_source=(ch.meta.get("source") if ch is not None else None) or ("primary" if ch is not None else None),
                      normalisation=norm, steps=[str(s.get("step")) for s in rr.provenance], corrections=corrections)


def _box(rr: ReadResult, detections: dict | None) -> list[float] | None:
    d = (detections or {}).get(rr.field) or {}
    b = d.get("box_in_original") or d.get("box") or _detect_step(rr).get("box")
    return [round(float(v), 2) for v in b] if b else None


def _from_rr(name: str, rr: ReadResult, ctx: dict, value: object | None = "__same__", raw: str | None = "__same__",
             status: str | None = None, extra_reasons: list[str] | None = None) -> CanonicalField:
    return CanonicalField(
        name=name, status=status or rr.state,  # type: ignore[arg-type]
        raw_text=rr.raw_text if raw == "__same__" else raw,
        value=rr.value_normalised if value == "__same__" else value,
        box=_box(rr, ctx.get("detections")), confidence=rr.confidence, calibration=rr.calibration,
        source_format=ctx.get("format"), extracted_at=ctx.get("extracted_at"),
        reasons=list(rr.reasons) + list(extra_reasons or []),
        provenance=_provenance(rr, ctx.get("image_sha256"), ctx.get("run", 0)))


# ------------------------------------------------------------------ derived fields
def _micr_part(rr: ReadResult, key: str, name: str, ctx: dict) -> CanonicalField:
    v = rr.value_normalised if isinstance(rr.value_normalised, dict) else None
    f = _from_rr(name, rr, ctx, value=(v or {}).get(key), raw=rr.raw_text,
                 extra_reasons=[f"derived from the MICR line ({key}); optical read, magnetic ink not verified"])
    if f.value is None and f.status == "confident":
        f.status = "uncertain"
        f.reasons.append(f"MICR line has no {key}")
    f.provenance.derived_from = ["micr_line"]
    return f


def _bank_parts(rr: ReadResult, ctx: dict) -> tuple[CanonicalField, CanonicalField]:
    ch = _chosen(rr)
    lines = [str(x).strip() for x in (ch.meta.get("lines") if ch is not None else None) or [] if str(x).strip()]
    method = "first line of the bank block = bank name; remaining lines = branch/address"
    if len(lines) >= 2:
        name_v, branch_v, why = lines[0], " ".join(lines[1:]), []
    else:
        name_v, branch_v = rr.value_normalised, None
        why = ["bank block read as a single line: bank name and branch could not be separated"]
    name = _from_rr("bank_name", rr, ctx, value=name_v, extra_reasons=[method] if not why else why)
    branch = _from_rr("bank_branch", rr, ctx, value=branch_v, extra_reasons=[method] if not why else why)
    if branch_v is None and branch.status in ("confident", "uncertain"):
        branch.status = "uncertain"
    for f in (name, branch):
        f.provenance.derived_from = ["bank_block"]
    return name, branch


def _amount_paise(words: CanonicalField, figs: CanonicalField, ctx: dict) -> CanonicalField:
    """The amount used downstream. Never picks a side when the two independent reads disagree."""
    f = CanonicalField(name="amount_paise", status="not_detected", source_format=ctx.get("format"), extracted_at=ctx.get("extracted_at"),
                       provenance=Provenance(image_sha256=ctx.get("image_sha256"), derived_from=["amount_words", "amount_figures"]))
    w, g = words.value if isinstance(words.value, int) else None, figs.value if isinstance(figs.value, int) else None
    if w is not None and g is not None and w == g:
        f.value = w
        f.status = "confident" if words.status == "confident" and figs.status == "confident" else "uncertain"
        f.reasons.append("amount in words equals amount in figures" + ("" if f.status == "confident" else " (at least one read is not confident)"))
    elif w is not None and g is not None:
        f.status = "uncertain"
        f.reasons.append(f"amount in words ({w}) differs from amount in figures ({g}): no value chosen (rule EX-01 decides)")
    elif w is not None or g is not None:
        f.value, f.status = (w if w is not None else g), "uncertain"
        f.reasons.append(f"only the amount in {'words' if w is not None else 'figures'} was read: not corroborated")
    else:
        both = {words.status, figs.status}
        f.status = "not_detected" if both == {"not_detected"} else "not_checked" if both <= {"not_checked", "not_applicable"} else "uncertain"
        f.reasons.append("no amount could be read from either field")
    return f


# ------------------------------------------------------------------ builders
def build(read_results: dict[str, ReadResult], *, cheque_id: str | None = None, run: int = 0, fmt: str | None = None,
          format_status: str | None = None, mode: str | None = None, image: dict | None = None, detections: dict | None = None,
          extracted_at: str | None = None, not_read_reason: str | None = None,
          applicability: dict[str, dict[str, str]] | None = None) -> CanonicalCheque:
    """Canonical record from reader results. ``not_read_reason`` explains why nothing was extracted (e.g. recapture);
    every field then becomes not_checked with that reason instead of being silently empty."""
    image = image or {}
    ctx = {"format": fmt, "detections": detections, "extracted_at": extracted_at, "image_sha256": image.get("sha256"), "run": run}
    na = (applicability if applicability is not None else load_applicability()).get(fmt or "", {})
    out: dict[str, CanonicalField] = {}
    for name in CANONICAL_FIELDS:
        if name in na:
            out[name] = CanonicalField(name=name, status="not_applicable", source_format=fmt, reasons=[na[name]])
            continue
        if name in UNSUPPORTED:
            out[name] = CanonicalField(name=name, status="unsupported", source_format=fmt, reasons=[UNSUPPORTED[name]])
            continue
        if name == "amount_paise" or name in ("bank_name", "bank_branch"):
            continue  # derived below
        src = SOURCE[name]
        rr = read_results.get(src)
        if rr is None:
            out[name] = CanonicalField(name=name, status="not_checked", source_format=fmt,
                                       reasons=[not_read_reason or f"no {src} result recorded for this run"])
            continue
        if name in ("cheque_number", "micr_code"):
            out[name] = _micr_part(rr, name, name, ctx)
        elif name == "signature_image":
            f = _from_rr(name, rr, ctx, value=None, raw=None)
            if f.provenance.crop_sha256:
                f.value = {"crop_sha256": f.provenance.crop_sha256, "crop_path": f.provenance.crop_path}
                f.status = "uncertain" if rr.state in ("unsupported", "uncertain", "confident") else rr.state  # type: ignore[assignment]
                f.reasons.append("signature REGION located (image crop); localisation has no calibrated threshold; "
                                 "similarity is assessed by SG-01, never authenticity")
            out[name] = f
        else:
            out[name] = _from_rr(name, rr, ctx)
    bb = read_results.get("bank_block")
    for n in ("bank_name", "bank_branch"):
        if n not in out:
            out[n] = None  # type: ignore[assignment]
    if bb is not None and out.get("bank_name") is None:
        out["bank_name"], out["bank_branch"] = _bank_parts(bb, ctx)
    for n in ("bank_name", "bank_branch"):
        if out.get(n) is None:
            out[n] = CanonicalField(name=n, status="not_checked", source_format=fmt, reasons=[not_read_reason or "no bank_block result recorded"])
    if "amount_paise" not in out:
        out["amount_paise"] = _amount_paise(out["amount_words"], out["amount_figures"], ctx)
        if not_read_reason and out["amount_paise"].status in ("not_detected", "not_checked"):
            out["amount_paise"].status, out["amount_paise"].reasons = "not_checked", [not_read_reason]
    ordered = {n: out[n] for n in CANONICAL_FIELDS}
    return CanonicalCheque(cheque_id=cheque_id, run=run, format=fmt, format_status=format_status, mode=mode, image=image, fields=ordered)


def from_db(session, cheque_id: str, run: int = 0) -> CanonicalCheque | None:  # noqa: ANN001
    """Canonical record of a stored cheque run (works for records created before this phase)."""
    from sqlmodel import select

    from core.db import Cheque, DecisionRow, FieldResult

    c = session.get(Cheque, cheque_id)
    if c is None:
        return None
    rows = session.exec(select(FieldResult).where(FieldResult.cheque_id == cheque_id, FieldResult.run == run)).all()
    rrs = {r.field: ReadResult.model_validate_json(r.provenance) for r in rows}
    hist = json.loads(c.stage_history or "[]")
    extracted_at = next((h.get("at") for h in hist if h.get("stage") == "EXTRACTED" and int(h.get("run", 0)) == 0), None)
    if run:
        extracted_at = next((h.get("at") for h in hist if h.get("stage") in ("EXTRACTED", "REVIEWED") and int(h.get("run", 0)) == run),
                            extracted_at)
    reason = None
    if not rows:
        dec = session.exec(select(DecisionRow).where(DecisionRow.cheque_id == cheque_id, DecisionRow.run == run)).first()
        reason = ("extraction was not run: image quality failed (RECAPTURE)" if dec is not None and dec.outcome == "RECAPTURE"
                  else "processing failed before extraction" if c.stage == "FAILED"
                  else f"extraction not completed (stage {c.stage})")
    finfo = json.loads(c.format_info) if c.format_info else None
    return build(rrs, cheque_id=c.id, run=run, fmt=c.format, format_status=(finfo or {}).get("status"), mode=c.mode,
                 image={"sha256": c.image_sha256, "width": c.image_width, "height": c.image_height},
                 detections=json.loads(c.detections) if c.detections else None, extracted_at=extracted_at, not_read_reason=reason)


# ------------------------------------------------------------------ provenance verification
def verify_provenance(rec: CanonicalCheque, image_path: str | Path | None = None, original: CanonicalCheque | None = None) -> list[str]:
    """Problems found tracing values back to their sources ([] = fully traceable).

    * the stored image hashes to the recorded sha256;
    * each crop file exists and hashes to its recorded crop_sha256;
    * extracted fields name their reader(s) and detection source;
    * every human correction records who, why and the PREVIOUS value, and (given the original run) that previous value
      equals the original model output - corrections never erase it.
    """
    problems: list[str] = []
    if image_path is not None:
        p = Path(image_path)
        if not p.is_file():
            problems.append(f"image file missing: {p}")
        elif rec.image.get("sha256") and hashlib.sha256(p.read_bytes()).hexdigest() != rec.image["sha256"]:
            problems.append("image file does not match the recorded sha256")
    for name, f in rec.fields.items():
        if f.status in ("not_applicable", "not_checked", "unsupported") or f.provenance.derived_from == ["amount_words", "amount_figures"]:
            continue
        pv = f.provenance
        if f.status != "not_detected":
            if not pv.readers and name != "signature_image":
                problems.append(f"{name}: no reader/model id recorded")
            if not pv.region_source:
                problems.append(f"{name}: no detection source recorded")
        if pv.crop_path:
            cp = Path(pv.crop_path)
            if not cp.is_file():
                problems.append(f"{name}: crop file missing ({cp})")
            elif hashlib.sha256(cp.read_bytes()).hexdigest() != pv.crop_sha256:  # crop_sha256 = sha256 of the stored PNG
                problems.append(f"{name}: crop file does not match crop_sha256")
        for c in pv.corrections:
            if not c.by or not c.reason:
                problems.append(f"{name}: human correction without author or reason")
            if original is not None:
                # a cheque-number correction is stored against the whole MICR record: compare with the original MICR value
                src = pv.derived_from[0] if pv.derived_from == ["micr_line"] else name
                of = original.fields.get(src)
                if of is not None and json.dumps(of.value, default=str) != json.dumps(c.previous_value, default=str):
                    problems.append(f"{name}: correction's previous value {c.previous_value!r} != original output {of.value!r}")
    return problems
