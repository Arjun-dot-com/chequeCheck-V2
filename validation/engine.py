"""Rules engine (registry + run), risk banding and the decision engine.

Decision precedence (first match wins) — exactly as specified, with two documented closures:
  1) IQ-01 fail                                  -> RECAPTURE (not a decision)
  2) any HARD rule fail_verified                  -> REJECTED (+ return reasons)
  3) RL-02 post-dated, fail_verified              -> ON_HOLD (+ release date)
     (an *unverified* post-date — date not confident — goes to step 4 instead of holding on a guess)
  4) any HARD fail_unverified; any REQUIRED check not_checked; any critical field not confident;
     SG-01 in uncertain band; AC-05 mismatch;
     + any other check failure (non-hard, verified or unverified)   -> NEEDS_REVIEW
  5) risk band high                               -> NEEDS_REVIEW
  6) else                                         -> APPROVED
Invariant (asserted): APPROVED requires every critical field to be confident.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

from .rules_base import CheckResult, FieldView, Mode, QualityMetrics, RuleContext, load_rules_config
from .rules_catalogue import CATALOGUE, Rule

DecisionOutcome = Literal["RECAPTURE", "REJECTED", "ON_HOLD", "NEEDS_REVIEW", "APPROVED"]


class Risk(BaseModel):
    band: Literal["low", "medium", "high"]
    reasons: list[str] = Field(default_factory=list)
    calibrated: bool = False
    inputs: list[str] = Field(default_factory=lambda: ["SG-01", "AC-05", "TM-02"])


class Decision(BaseModel):
    outcome: DecisionOutcome
    step: int
    deciding_rule: str
    reasons: list[str] = Field(default_factory=list)
    return_reasons: list[str] = Field(default_factory=list)
    release_date: str | None = None


class RulesEngine:
    def __init__(self, cfg: dict | None = None, rules: list[Rule] | None = None) -> None:
        self.cfg = cfg or load_rules_config()
        self.rules = rules or [cls() for cls in CATALOGUE]
        self.version = self.cfg["version"]
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rule ids in registry")

    def context(self, mode: Mode, fields: dict[str, FieldView], today: dt.date, quality: QualityMetrics | None = None,
                bank: object | None = None, cheque_ref: str | None = None, signature: dict | None = None) -> RuleContext:
        return RuleContext(mode=mode, fields=fields, today=today, cfg=self.cfg, quality=quality, bank=bank,
                           cheque_ref=cheque_ref, signature=signature)

    def run(self, ctx: RuleContext) -> list[CheckResult]:
        return [r.run(ctx) for r in self.rules]


def risk_band(checks: list[CheckResult]) -> Risk:
    """Low/medium/high from SG-01, AC-05, TM-02 only. not_checked is never 'low risk'. Uncalibrated."""
    by = {c.rule_id: c for c in checks}
    high: list[str] = []
    medium: list[str] = []
    sg, pp, tm = by.get("SG-01"), by.get("AC-05"), by.get("TM-02")
    if sg is not None:
        if sg.outcome == "fail_verified":
            high.append("SG-01: signature above reject threshold")
        elif sg.outcome == "fail_unverified":
            medium.append("SG-01: signature in uncertain band")
        elif sg.outcome == "not_checked":
            medium.append(f"SG-01 not checked: {sg.reason}")
    if pp is not None:
        if pp.failed:
            high.append(f"AC-05: {pp.reason}")
        elif pp.outcome == "not_checked" and pp.requirement == "required":
            medium.append(f"AC-05 not checked: {pp.reason}")
    if tm is not None:
        flags = list(tm.details.get("flags", []))  # type: ignore[arg-type]
        if tm.failed and len(flags) >= 2:
            high.append(f"TM-02: {'; '.join(flags)}")
        elif tm.failed:
            medium.append(f"TM-02: {tm.reason}")
        elif tm.outcome == "not_checked":
            medium.append(f"TM-02 not checked: {tm.reason}")
    if high:
        return Risk(band="high", reasons=high + medium)
    if medium:
        return Risk(band="medium", reasons=medium)
    applicable = [c for c in (sg, pp, tm) if c is not None and c.outcome != "not_applicable"]
    return Risk(band="low", reasons=["SG-01/AC-05/TM-02 passed"] if applicable else ["no risk inputs applicable in this mode"])


def decide(checks: list[CheckResult], fields: dict[str, FieldView], risk: Risk, critical_fields: list[str]) -> Decision:
    by = {c.rule_id: c for c in checks}

    # 1) image quality
    iq = by.get("IQ-01")
    if iq is not None and iq.failed:
        return Decision(outcome="RECAPTURE", step=1, deciding_rule="IQ-01", reasons=[iq.reason])

    # 2) hard verified failures
    hard_fv = [c for c in checks if c.hard and c.outcome == "fail_verified"]
    if hard_fv:
        return Decision(outcome="REJECTED", step=2, deciding_rule=hard_fv[0].rule_id,
                        reasons=[f"{c.rule_id}: {c.reason}" for c in hard_fv],
                        return_reasons=[str(c.details.get("return_reason") or c.name) for c in hard_fv])

    # 3) post-dated (verified)
    rl02 = by.get("RL-02")
    if rl02 is not None and rl02.outcome == "fail_verified":
        return Decision(outcome="ON_HOLD", step=3, deciding_rule="RL-02", reasons=[rl02.reason],
                        release_date=str(rl02.details.get("release_date")))

    # 4) review triggers
    review: list[tuple[str, str]] = []
    for c in checks:
        if c.hard and c.outcome == "fail_unverified":
            review.append((c.rule_id, f"hard rule unverified failure: {c.reason}"))
    for c in checks:
        if c.requirement == "required" and c.outcome == "not_checked":
            review.append((c.rule_id, f"required check not done: {c.reason}"))
    for f in critical_fields:
        st = fields.get(f, FieldView(state="not_detected")).state
        if st != "confident":
            review.append((f"field:{f}", f"critical field {f} is {st}"))
    sg = by.get("SG-01")
    if sg is not None and sg.outcome == "fail_unverified" and sg.details.get("band") == "uncertain":
        review.append(("SG-01", "signature in uncertain band"))
    pp = by.get("AC-05")
    if pp is not None and pp.failed:
        review.append(("AC-05", f"Positive Pay: {pp.reason}"))
    for c in checks:
        if c.failed and not c.hard and c.rule_id not in ("IQ-01", "AC-05"):  # IQ handled in 1, AC-05 above
            review.append((c.rule_id, f"check failed: {c.reason}"))
        if c.rule_id == "RL-02" and c.outcome == "fail_unverified":
            review.append(("RL-02", f"possibly post-dated (date not confident): {c.reason}"))
    if review:
        seen: set[str] = set()
        uniq = [(k, r) for k, r in review if not (r in seen or seen.add(r))]  # type: ignore[func-returns-value]
        return Decision(outcome="NEEDS_REVIEW", step=4, deciding_rule=uniq[0][0], reasons=[f"{k}: {r}" for k, r in uniq])

    # 5) risk
    if risk.band == "high":
        return Decision(outcome="NEEDS_REVIEW", step=5, deciding_rule="risk:high", reasons=risk.reasons)

    # 6) approve — invariant
    not_conf = [f for f in critical_fields if fields.get(f, FieldView(state="not_detected")).state != "confident"]
    if not_conf:  # unreachable by construction (step 4); kept as a hard guard
        raise AssertionError(f"invariant violated: APPROVED with non-confident critical fields {not_conf}")
    return Decision(outcome="APPROVED", step=6, deciding_rule="all-checks", reasons=["all required checks passed; critical fields confident"])
