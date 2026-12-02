"""Human review + maker-checker (Phase 6).

* Review queue: cheques whose system decision is NEEDS_REVIEW, oldest first.
* A reviewer submits field corrections (each with a reason) and a proposed outcome (with a reason).
  Corrections create a NEW run of field_result rows (originals are never overwritten); rules + decision
  are re-run on the corrected values and stored for that run — both the original and the corrected
  system decisions are kept.
* A checker (a DIFFERENT user — enforced here) must approve/reject the proposal when:
  amount >= checker_amount_limit_paise, or the proposal is REJECTED, or the amount is unknown.
  Otherwise the reviewer's proposal is final.
* If, with the corrected values, the system decision is REJECTED (a hard rule fails on confirmed
  values) or ON_HOLD (verified post-dated), the reviewer can only propose that same outcome.
"""

from __future__ import annotations

import datetime as dt
import json
import re

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from core.db import Actor, Cheque, DecisionRow, FieldResult, Review, audit, now
from core.orchestrator import Orchestrator, UploadRejected
from cv_core.readers.base import ReadResult

CORRECTABLE = ("payee", "amount_words", "amount_figures", "date", "account_number", "ifsc", "cheque_number")
PROPOSALS = ("APPROVED", "REJECTED", "ON_HOLD")


class _Strict(BaseModel):
    """Request bodies never carry identity: unknown keys (e.g. 'user_id', 'username', 'actor') are rejected."""

    model_config = {"extra": "forbid"}


class Correction(_Strict):
    field: str
    value: str
    reason: str = Field(min_length=3)


class ReviewSubmission(_Strict):
    corrections: list[Correction] = Field(default_factory=list)
    proposed_outcome: str
    reason: str = Field(min_length=3)


class CheckSubmission(_Strict):
    action: str  # approve | reject
    reason: str = Field(min_length=3)


class RemarkSubmission(_Strict):
    text: str = Field(min_length=3, max_length=2000)


def normalise_correction(field: str, value: str) -> object:
    """Validate + normalise a human-entered value. Money: integer paise only."""
    v = value.strip()
    if field in ("amount_words", "amount_figures"):
        if not re.fullmatch(r"\d{1,12}", v):
            raise UploadRejected(f"{field}: enter the amount as integer paise (e.g. 12500000 for Rs 1,25,000)")
        if int(v) <= 0:
            raise UploadRejected(f"{field}: amount must be positive")
        return int(v)
    if field == "date":
        try:
            return dt.date.fromisoformat(v).isoformat()
        except ValueError:
            raise UploadRejected("date: use YYYY-MM-DD") from None
    if field == "account_number":
        if not re.fullmatch(r"\d{9,18}", v):
            raise UploadRejected("account_number: 9-18 digits")
        return v
    if field == "ifsc":
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", v.upper()):
            raise UploadRejected("ifsc: invalid format")
        return v.upper()
    if field == "cheque_number":
        if not re.fullmatch(r"\d{6}", v):
            raise UploadRejected("cheque_number: 6 digits")
        return v
    if field == "payee":
        if not v:
            raise UploadRejected("payee: empty")
        return " ".join(v.upper().split())
    raise UploadRejected(f"field {field} cannot be corrected")


class ReviewService:
    def __init__(self, orc: Orchestrator, checker_amount_limit_paise: int = 1_00_000 * 100) -> None:
        self.orc = orc
        self.limit = checker_amount_limit_paise

    # ------------------------------------------------------------------ queues
    def _decision(self, s: Session, cid: str, run: int) -> DecisionRow | None:
        return s.exec(select(DecisionRow).where(DecisionRow.cheque_id == cid, DecisionRow.run == run)).first()

    def _amount(self, s: Session, cid: str, run: int) -> int | None:
        for f in ("amount_figures", "amount_words"):
            r = s.exec(select(FieldResult).where(FieldResult.cheque_id == cid, FieldResult.run == run, FieldResult.field == f)).first()
            if r is not None and r.value:
                v = json.loads(r.value)
                if isinstance(v, int) and r.state in ("confident", "uncertain"):
                    return v
        return None

    def review_queue(self) -> list[dict]:
        with Session(self.orc.engine) as s:
            items = []
            for c in s.exec(select(Cheque).where(Cheque.stage.in_(("DECIDED", "IN_REVIEW"))).order_by(Cheque.created_at)).all():  # type: ignore[attr-defined]
                base = c.base_run or 0
                d = self._decision(s, c.id, base)
                if d is None or not self.orc.awaiting_review(s, c):
                    continue
                items.append({"id": c.id, "created_at": c.created_at, "mode": c.mode, "stage": c.stage,
                              "amount_paise": self._amount(s, c.id, base), "deciding_rule": d.deciding_rule,
                              "reasons": json.loads(d.reasons)[:3], "base_run": base,
                              "uploaded_by": json.loads(c.uploader_snapshot) if c.uploader_snapshot else None,
                              "review_started_by_id": c.review_started_by_id})
            return items

    def checker_queue(self) -> list[dict]:
        with Session(self.orc.engine) as s:
            out = []
            for c in s.exec(select(Cheque).where(Cheque.stage == "REVIEWED").order_by(Cheque.created_at)).all():  # type: ignore[arg-type]
                if not c.checker_required or c.final_outcome:
                    continue
                prop = s.exec(select(Review).where(Review.cheque_id == c.id, Review.action == "propose")
                              .order_by(Review.id.desc())).first()  # type: ignore[union-attr]
                out.append({"id": c.id, "created_at": c.created_at, "mode": c.mode, "proposed_outcome": c.proposed_outcome,
                            "proposed_by": prop.username if prop else None, "proposed_by_id": c.proposed_by,
                            "proposal": json.loads(prop.payload) if prop else {},
                            "amount_paise": self._amount(s, c.id, c.review_run or 0)})
            return out

    # ------------------------------------------------------------------ reviewer
    def submit(self, cid: str, actor: Actor, sub: ReviewSubmission) -> dict:
        user_id, username = actor.user_id, actor.username
        if sub.proposed_outcome not in PROPOSALS:
            raise UploadRejected("invalid proposed outcome")
        with Session(self.orc.engine) as s:
            c = s.get(Cheque, cid)
            if c is None:
                raise KeyError(cid)
            base = c.base_run or 0
            d0 = self._decision(s, cid, base)
            if d0 is None or not self.orc.awaiting_review(s, c):
                raise UploadRejected("cheque is not awaiting review")
            fields = {f.field: f for f in s.exec(select(FieldResult).where(FieldResult.cheque_id == cid, FieldResult.run == base)).all()}
            runs = [r.run for r in s.exec(select(DecisionRow).where(DecisionRow.cheque_id == cid)).all()]
            run = max(runs) + 1
            corrected: dict[str, dict] = {}
            for corr in sub.corrections:
                target = "micr_line" if corr.field == "cheque_number" else corr.field
                if corr.field not in CORRECTABLE or target not in fields:
                    raise UploadRejected(f"field {corr.field} cannot be corrected")
                corrected[corr.field] = {"value": normalise_correction(corr.field, corr.value), "reason": corr.reason}
            for name, orig in fields.items():  # copy every field into the new run (never overwrite the base run)
                rr = ReadResult.model_validate_json(orig.provenance)
                key = "cheque_number" if name == "micr_line" else name
                if key in corrected:
                    new_val = corrected[key]["value"]
                    if name == "micr_line":
                        base = dict(rr.value_normalised) if isinstance(rr.value_normalised, dict) else {}
                        new_val = {**base, "cheque_number": new_val}
                    # each correction is its own audit event, with the original and the corrected value
                    audit(s, actor, "field.corrected", f"cheque:{cid}",
                          {"field": key, "reason": corrected[key]["reason"], "run": run, "from_run": base},
                          before={"value": orig.value and json.loads(orig.value), "state": orig.state, "confidence": orig.confidence,
                                  "raw_text": orig.raw_text},
                          after={"value": corrected[key]["value"], "state": "confident", "confidence": None})
                    rr = rr.model_copy(update={
                        # a human-entered value has no model score: confidence None (never the old model score)
                        "value_normalised": new_val, "state": "confident", "calibration": "human_review", "confidence": None,
                        "raw_text": str(corrected[key]["value"]),
                        "provenance": rr.provenance + [{"step": "human_correction", "by": username, "by_id": user_id,
                                                        "by_name": actor.full_name, "by_role": actor.role, "at": now(),
                                                        "reason": corrected[key]["reason"], "previous_value": orig.value and json.loads(orig.value),
                                                        "previous_state": orig.state, "previous_confidence": orig.confidence}],
                        "reasons": rr.reasons + [f"value corrected by reviewer {username}: {corrected[key]['reason']}"]})
                s.add(FieldResult(cheque_id=cid, run=run, field=name, state=rr.state, value=json.dumps(rr.value_normalised),
                                  raw_text=rr.raw_text, confidence=rr.confidence, calibration=rr.calibration,
                                  provenance=rr.model_dump_json()))
            s.commit()
            rows = list(s.exec(select(FieldResult).where(FieldResult.cheque_id == cid, FieldResult.run == run)).all())
            from validation.rules_base import QualityMetrics

            q = QualityMetrics.model_validate_json(c.quality) if c.quality else None
            d_new = self.orc._validate_and_decide(s, c, run, rows, q, record_presentation=False)
            # Humans cannot approve past a HARD rule that fails on human-confirmed values, nor release a
            # verified post-dated cheque early. (The corrected run is kept on record either way.)
            blocked = ((d_new.outcome == "REJECTED" and sub.proposed_outcome != "REJECTED")
                       or (d_new.outcome == "ON_HOLD" and sub.proposed_outcome != "ON_HOLD"))
            if blocked:
                audit(s, actor, "review.proposal_blocked", f"cheque:{cid}",
                      {"run": run, "proposed_outcome": sub.proposed_outcome, "system_decision_after_corrections": d_new.outcome,
                       "deciding_rule": d_new.deciding_rule})
                s.commit()
                raise UploadRejected(f"with the corrected values the system decision is {d_new.outcome} "
                                     f"({d_new.reasons[0] if d_new.reasons else d_new.deciding_rule}); "
                                     f"propose {d_new.outcome} instead")
            amount = self._amount(s, cid, run)
            checker = (amount is None or amount >= self.limit or sub.proposed_outcome == "REJECTED"
                       or (sub.proposed_outcome == "APPROVED" and d_new.outcome == "REJECTED"))
            c = s.get(Cheque, cid)
            assert c is not None
            c.review_run, c.proposed_outcome, c.proposed_by, c.checker_required = run, sub.proposed_outcome, user_id, checker
            payload = {"run": run, "base_run": base, "corrections": {k: {"value": v["value"], "reason": v["reason"]} for k, v in corrected.items()},
                       "proposed_outcome": sub.proposed_outcome, "reason": sub.reason,
                       "system_decision_original": d0.outcome, "system_decision_after_corrections": d_new.outcome,
                       "checker_required": checker}
            s.add(Review(cheque_id=cid, user_id=user_id, username=username, action="propose", notes=sub.reason, payload=json.dumps(payload)))
            self.orc._advance(s, c, "REVIEWED")
            audit(s, actor, "review.propose", f"cheque:{cid}", payload, after={"proposed_outcome": sub.proposed_outcome})
            if not checker:
                self._finalise(s, c, sub.proposed_outcome, actor, run)
            s.commit()
            return {"stage": c.stage, "run": run, "checker_required": checker, "final_outcome": c.final_outcome,
                    "system_decision_after_corrections": d_new.outcome}

    # ------------------------------------------------------------------ checker
    def check(self, cid: str, actor: Actor, sub: CheckSubmission) -> dict:
        user_id, username = actor.user_id, actor.username
        if sub.action not in ("approve", "reject"):
            raise UploadRejected("invalid action")
        with Session(self.orc.engine) as s:
            c = s.get(Cheque, cid)
            if c is None:
                raise KeyError(cid)
            if c.stage != "REVIEWED" or not c.checker_required or c.final_outcome:
                raise UploadRejected("no proposal awaiting a checker")
            if user_id is None:
                raise UploadRejected("checker identity not established")
            if c.proposed_by == user_id:  # user IDs come from the authenticated session only
                raise UploadRejected("the checker must be a different user from the reviewer")
            s.add(Review(cheque_id=cid, user_id=user_id, username=username, action=f"check_{sub.action}", notes=sub.reason,
                         payload=json.dumps({"proposed_outcome": c.proposed_outcome, "run": c.review_run})))
            audit(s, actor, f"review.check_{sub.action}", f"cheque:{cid}",
                  {"proposed_outcome": c.proposed_outcome, "reason": sub.reason, "proposed_by_id": c.proposed_by, "run": c.review_run})
            if sub.action == "approve":
                self.orc._advance(s, c, "CHECKED")
                self._finalise(s, c, c.proposed_outcome or "NEEDS_REVIEW", actor, c.review_run or 0)
            else:  # back to the review queue; the next proposal starts a fresh run
                c.proposed_outcome = c.proposed_by = None
                c.checker_required = None
                c.review_started_by_id = None
                self.orc._advance(s, c, "IN_REVIEW")
            s.commit()
            return {"stage": c.stage, "final_outcome": c.final_outcome}

    def _finalise(self, s: Session, c: Cheque, outcome: str, actor: Actor, run: int) -> None:
        c.final_outcome, c.final_by, c.final_by_id, c.final_at = outcome, actor.username, actor.user_id, now()
        s.add(c)
        audit(s, actor, "cheque.final_outcome", f"cheque:{c.id}", {"outcome": outcome, "run": run}, after={"final_outcome": outcome})
        if outcome == "APPROVED" and c.mode == "paying":
            rows = s.exec(select(FieldResult).where(FieldResult.cheque_id == c.id, FieldResult.run == run)).all()
            vals = {r.field: json.loads(r.value) if r.value else None for r in rows}
            micr = vals.get("micr_line") if isinstance(vals.get("micr_line"), dict) else {}
            self.orc._record_presentation(s, c, vals.get("account_number"), (micr or {}).get("cheque_number"))  # type: ignore[arg-type]

    # ------------------------------------------------------------------ Phase 8: start review, remarks
    def start(self, cid: str, actor: Actor) -> dict:
        """Record that this person has started reviewing the cheque (accountability; not an exclusive lock)."""
        with Session(self.orc.engine) as s:
            c = s.get(Cheque, cid)
            if c is None:
                raise KeyError(cid)
            if not self.orc.awaiting_review(s, c):
                raise UploadRejected("cheque is not awaiting review")
            before = c.review_started_by_id
            c.review_started_by_id = actor.user_id
            if c.stage == "DECIDED":
                self.orc._advance(s, c, "IN_REVIEW")
            s.add(c)
            audit(s, actor, "review.start", f"cheque:{cid}", {"base_run": c.base_run or 0},
                  before={"review_started_by_id": before}, after={"review_started_by_id": actor.user_id})
            s.commit()
            return {"stage": c.stage, "review_started_by_id": actor.user_id}

    def remark(self, cid: str, actor: Actor, sub: RemarkSubmission) -> dict:
        with Session(self.orc.engine) as s:
            c = s.get(Cheque, cid)
            if c is None:
                raise KeyError(cid)
            s.add(Review(cheque_id=cid, user_id=actor.user_id or "", username=actor.username, action="remark", notes=sub.text,
                         payload=json.dumps({"by_name": actor.full_name, "by_role": actor.role})))
            row = audit(s, actor, "review.remark", f"cheque:{cid}", {"text": sub.text})
            s.commit()
            return {"event_id": row.event_id, "at": row.at}

    def history(self, cid: str) -> list[dict]:
        with Session(self.orc.engine) as s:
            return [{"at": r.created_at, "by": r.username or r.user_id, "by_id": r.user_id or None, "action": r.action, "notes": r.notes,
                     "payload": json.loads(r.payload or "{}")}
                    for r in s.exec(select(Review).where(Review.cheque_id == cid).order_by(Review.id)).all()]  # type: ignore[arg-type]
