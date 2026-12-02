"""Decision engine: table-driven tests over every precedence branch + the APPROVED invariant."""

from __future__ import annotations

import random

import pytest

from validation.engine import Risk, decide, risk_band
from validation.rules_base import CheckResult, FieldView

CRIT = ["payee", "amount_words", "amount_figures", "date", "micr_line", "account_number"]
HARD = {"EX-01", "RL-01", "AC-01", "AC-02", "AC-03", "AC-04", "AC-06"}
ALL_RULES = ["IQ-01", "EX-01", "EX-02", "EX-03", "EX-04", "EX-05", "EX-06", "EX-07", "RL-01", "RL-02", "RL-03",
             "RL-04", "AC-01", "AC-02", "AC-03", "AC-04", "AC-05", "AC-06", "SG-01", "TM-02", "FM-01"]
OPTIONAL = {"EX-04", "EX-06", "RL-03", "RL-04", "TM-02"}


def chk(rid: str, outcome: str = "pass", requirement: str | None = None, **details: object) -> CheckResult:
    return CheckResult(rule_id=rid, name=rid, outcome=outcome,  # type: ignore[arg-type]
                       requirement=requirement or ("optional" if rid in OPTIONAL else "required"),
                       hard=rid in HARD, reason=f"{rid} {outcome}", details=details)


def all_pass(**over: CheckResult) -> list[CheckResult]:
    base = {r: chk(r) for r in ALL_RULES}
    base.update({k.replace("_", "-"): v for k, v in over.items()})
    return list(base.values())


def fields(**states: str) -> dict[str, FieldView]:
    out = {f: FieldView(state="confident", value="x") for f in CRIT}
    for k, v in states.items():
        out[k] = FieldView(state=v, value=None if v in ("not_detected", "unsupported") else "x")  # type: ignore[arg-type]
    return out


LOW, MED, HIGH = Risk(band="low"), Risk(band="medium", reasons=["m"]), Risk(band="high", reasons=["h"])

# (case id, checks, fields, risk, expected outcome, expected deciding rule / step)
CASES = [
    # --- step 1: recapture beats everything
    ("iq_fail", all_pass(IQ_01=chk("IQ-01", "fail_verified")), fields(), LOW, "RECAPTURE", 1),
    ("iq_fail_and_hard_fail", all_pass(IQ_01=chk("IQ-01", "fail_verified"), EX_01=chk("EX-01", "fail_verified")), fields(), LOW, "RECAPTURE", 1),
    ("iq_fail_uncertain_fields", all_pass(IQ_01=chk("IQ-01", "fail_verified")), fields(payee="uncertain"), HIGH, "RECAPTURE", 1),
    # --- step 2: hard verified failures reject
    ("words_ne_figures_verified", all_pass(EX_01=chk("EX-01", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("stale_verified", all_pass(RL_01=chk("RL-01", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("stop_payment_verified", all_pass(AC_03=chk("AC-03", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("funds_verified", all_pass(AC_04=chk("AC-04", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("duplicate_verified", all_pass(AC_06=chk("AC-06", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("inactive_verified", all_pass(AC_01=chk("AC-01", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("leaf_not_issued_verified", all_pass(AC_02=chk("AC-02", "fail_verified")), fields(), LOW, "REJECTED", 2),
    ("hard_reject_beats_postdated", all_pass(EX_01=chk("EX-01", "fail_verified"), RL_02=chk("RL-02", "fail_verified", release_date="2027-01-01")), fields(), LOW, "REJECTED", 2),
    ("hard_reject_even_if_other_field_uncertain", all_pass(RL_01=chk("RL-01", "fail_verified")), fields(payee="uncertain"), HIGH, "REJECTED", 2),
    # --- step 3: post-dated hold
    ("postdated_verified", all_pass(RL_02=chk("RL-02", "fail_verified", release_date="2027-01-01")), fields(), LOW, "ON_HOLD", 3),
    ("postdated_beats_review", all_pass(RL_02=chk("RL-02", "fail_verified", release_date="2027-01-01"), RL_03=chk("RL-03", "not_checked", "required")), fields(payee="uncertain"), HIGH, "ON_HOLD", 3),
    # --- step 4: review triggers (Positive Pay moved to its own step 5 in Phase 7)
    ("words_ne_figures_unverified", all_pass(EX_01=chk("EX-01", "fail_unverified")), fields(amount_words="uncertain"), LOW, "NEEDS_REVIEW", 4),
    ("stale_unverified", all_pass(RL_01=chk("RL-01", "fail_unverified")), fields(date="uncertain"), LOW, "NEEDS_REVIEW", 4),
    ("postdated_unverified", all_pass(RL_02=chk("RL-02", "fail_unverified", release_date="2027-01-01")), fields(date="uncertain"), LOW, "NEEDS_REVIEW", 4),
    ("required_not_checked_bank_down", all_pass(AC_01=chk("AC-01", "not_checked")), fields(), LOW, "NEEDS_REVIEW", 4),
    ("sg01_not_checked_required", all_pass(SG_01=chk("SG-01", "not_checked")), fields(), LOW, "NEEDS_REVIEW", 4),
    ("critical_payee_uncertain", all_pass(), fields(payee="uncertain"), LOW, "NEEDS_REVIEW", 4),
    ("critical_amount_not_detected", all_pass(), fields(amount_figures="not_detected"), LOW, "NEEDS_REVIEW", 4),
    ("critical_micr_unsupported", all_pass(), fields(micr_line="unsupported"), LOW, "NEEDS_REVIEW", 4),
    ("sg01_uncertain_band", all_pass(SG_01=chk("SG-01", "fail_unverified", band="uncertain")), fields(), LOW, "NEEDS_REVIEW", 4),
    ("ac05_mismatch", all_pass(AC_05=chk("AC-05", "fail_verified", mismatch=["amount"])), fields(), LOW, "NEEDS_REVIEW", 5),
    ("nonhard_fail_verified_micr_structure", all_pass(EX_05=chk("EX-05", "fail_verified")), fields(), LOW, "NEEDS_REVIEW", 4),
    ("nonhard_fail_unverified_regions", all_pass(EX_07=chk("EX-07", "fail_unverified")), fields(), LOW, "NEEDS_REVIEW", 4),
    # --- optional not_checked does not block (but is reported, never 'pass')
    ("optional_not_checked_ok", all_pass(RL_03=chk("RL-03", "not_checked"), EX_04=chk("EX-04", "not_checked")), fields(), LOW, "APPROVED", 7),
    # --- step 4 (Phase 7): format not established never auto-approves
    ("format_unknown", all_pass(FM_01=chk("FM-01", "fail_unverified")), fields(), LOW, "NEEDS_REVIEW", 4),
    ("format_unavailable", all_pass(FM_01=chk("FM-01", "not_checked", "optional")), fields(), LOW, "NEEDS_REVIEW", 4),
    ("format_check_missing", [c for c in all_pass() if c.rule_id != "FM-01"], fields(), LOW, "NEEDS_REVIEW", 4),
    # --- step 5: Positive Pay mismatch after the step-4 triggers
    ("ac05_mismatch_and_uncertain_field", all_pass(AC_05=chk("AC-05", "fail_verified", mismatch=["amount"])), fields(payee="uncertain"), LOW, "NEEDS_REVIEW", 4),
    # --- step 6: high risk
    ("risk_high", all_pass(), fields(), HIGH, "NEEDS_REVIEW", 6),
    # --- step 7: approve
    ("all_clear_low_risk", all_pass(), fields(), LOW, "APPROVED", 7),
    ("all_clear_medium_risk", all_pass(), fields(), MED, "APPROVED", 7),
    ("presenting_mode_account_rules_na", all_pass(**{r.replace("-", "_"): chk(r, "not_applicable") for r in ("AC-01", "AC-02", "AC-03", "AC-04", "AC-05", "AC-06", "SG-01", "TM-02")}),
     fields(), LOW, "APPROVED", 7),
]


@pytest.mark.parametrize("case,checks,flds,risk,outcome,step", CASES, ids=[c[0] for c in CASES])
def test_decision_table(case: str, checks: list[CheckResult], flds: dict, risk: Risk, outcome: str, step: int) -> None:
    d = decide(checks, flds, risk, CRIT)
    assert d.outcome == outcome, (case, d)
    assert d.step == step, (case, d)
    if outcome == "REJECTED":
        assert d.return_reasons
    if outcome == "ON_HOLD":
        assert d.release_date == "2027-01-01"


def test_table_size() -> None:
    assert len(CASES) >= 25


@pytest.mark.parametrize("always_review", [True, False])
def test_mismatch_policy(always_review: bool) -> None:
    """words != figures. Fix-sprint policy (ex01_mismatch_always_review=True, the default): ALWAYS NEEDS_REVIEW.
    With the flag off (P4 behaviour): REJECTED only if both fields confident, else NEEDS_REVIEW."""
    from validation.rules_base import RuleContext
    from validation.rules_catalogue import EX01WordsEqualFigures

    cfg = {"hard_rules": ["EX-01"], "optional_rules": [], "ex01_mismatch_always_review": always_review}
    both = "NEEDS_REVIEW" if always_review else "REJECTED"
    for w_state, f_state, expected in [("confident", "confident", both), ("uncertain", "confident", "NEEDS_REVIEW"),
                                        ("confident", "uncertain", "NEEDS_REVIEW"), ("uncertain", "uncertain", "NEEDS_REVIEW")]:
        flds = fields(amount_words=w_state, amount_figures=f_state)
        flds["amount_words"] = FieldView(state=w_state, value=100_000)  # type: ignore[arg-type]
        flds["amount_figures"] = FieldView(state=f_state, value=900_000)  # type: ignore[arg-type]
        import datetime as dt

        ctx = RuleContext(mode="presenting", fields=flds, today=dt.date(2026, 11, 25), cfg=cfg)
        ex01 = EX01WordsEqualFigures().run(ctx)
        checks = [c for c in all_pass() if c.rule_id != "EX-01"] + [ex01]
        assert decide(checks, flds, LOW, CRIT).outcome == expected, (w_state, f_state)


def test_invariant_randomised() -> None:
    """Over random check/field combinations, APPROVED never occurs with a non-confident critical field."""
    rng = random.Random(7)
    outcomes = ["pass", "fail_verified", "fail_unverified", "not_checked", "not_applicable"]
    states = ["confident", "uncertain", "not_detected", "unsupported"]
    seen = set()
    for _ in range(5000):
        checks = [chk(r, rng.choice(outcomes) if rng.random() < 0.15 else "pass", band=rng.choice(["match", "uncertain", "mismatch"]))
                  for r in ALL_RULES]
        flds = fields(**{f: rng.choice(states) for f in CRIT if rng.random() < 0.1})
        d = decide(checks, flds, rng.choice([LOW, MED, HIGH]), CRIT)
        seen.add(d.outcome)
        if d.outcome == "APPROVED":
            assert all(flds[f].state == "confident" for f in CRIT)
            assert all(not c.failed for c in checks)
            assert not any(c.requirement == "required" and c.outcome == "not_checked" for c in checks)
            assert next(c for c in checks if c.rule_id == "FM-01").outcome == "pass"
    assert seen == {"RECAPTURE", "REJECTED", "ON_HOLD", "NEEDS_REVIEW", "APPROVED"}


def test_risk_band() -> None:
    assert risk_band([chk("SG-01", "fail_verified", band="mismatch")]).band == "high"
    assert risk_band([chk("SG-01", "fail_unverified", band="uncertain")]).band == "medium"
    assert risk_band([chk("AC-05", "fail_verified")]).band == "high"
    assert risk_band([chk("SG-01", "not_checked")]).band == "medium"  # not_checked is never low risk
    assert risk_band([chk("TM-02", "fail_unverified", flags=["a"])]).band == "medium"
    assert risk_band([chk("TM-02", "fail_unverified", flags=["a", "b"])]).band == "high"
    assert risk_band([chk("SG-01"), chk("AC-05"), chk("TM-02")]).band == "low"
    assert risk_band([chk("SG-01", "not_applicable")]).calibrated is False
