"""Phase 7: format-aware rule execution, uncertain/missing fields, decision precedence and explanations."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from validation.engine import RulesEngine, decide, risk_band
from validation.explain import explain
from validation.rules_base import FieldView
from validation.rules_catalogue import CATALOGUE

TODAY = dt.date(2026, 12, 2)
CTS = {"status": "identified", "format": "cts2010_synthetic", "layout": "cts2010_synthetic/malabar_pearl_bank", "similarity": 0.9,
       "margin": 0.3, "index_version": "t", "selection": "automatic"}
IDRBT = {"status": "identified", "format": "idrbt", "layout": "idrbt/axis", "similarity": 0.9, "margin": 0.3, "index_version": "t",
         "selection": "automatic"}
UNKNOWN = {"status": "unknown", "format": "unknown", "layout": "idrbt/axis", "reasons": ["similarity below threshold"]}
UNAVAILABLE = {"status": "unavailable", "format": "unknown", "reasons": ["format identifier not loaded"]}


def conf(value: object, raw: str | None = None, state: str = "confident") -> FieldView:
    return FieldView(state=state, value=value, raw_text=raw if raw is not None else str(value), confidence=0.97, source="detector")  # type: ignore[arg-type]


def good_fields(fmt: str = "cts2010") -> dict[str, FieldView]:
    micr = ({"layout": "synthetic_v1", "cheque_number": "123456", "micr_code": "400703002", "bank_code": "703"} if fmt == "cts2010"
            else {"layout": "india_cts", "cheque_number": "309100", "micr_code": "500211002", "bank_code": "211"})
    return {"payee": conf("RAVI KUMAR"), "amount_words": conf(150_000_00, "one lakh fifty thousand"),
            "amount_figures": conf(150_000_00, "1,50,000/-"), "date": conf("2026-11-20", "20112026"),
            "ifsc": conf("XNMB0588338" if fmt == "cts2010" else "UTIB0000001"), "account_number": conf("46702850445948"),
            "micr_line": conf(micr, "⑆123456⑆"), "signature": conf(None, "", state="confident"),
            "bank_block": conf("bank", "bank")}


def geometry(arrangement_ok: bool = True) -> dict[str, dict]:
    g = {"payee": [100, 200, 900, 260], "amount_words": [100, 300, 1100, 360], "amount_figures": [1300, 320, 1550, 380],
         "date": [1250, 80, 1580, 140], "signature": [1150, 500, 1500, 620], "micr_line": [350, 700, 1150, 760],
         "ifsc": [150, 140, 400, 170], "account_number": [150, 420, 500, 460]}
    if not arrangement_ok:
        g["micr_line"], g["date"] = [350, 40, 1150, 90], [100, 650, 400, 700]  # MICR at the top, date at the bottom
    return {k: {"box": v, "source": "detector"} for k, v in g.items()}


def run(fmt: dict | None, fields: dict[str, FieldView] | None = None, mode: str = "presenting", geom: dict | None = None,
        cfg_over: dict | None = None) -> tuple[list, object]:
    eng = RulesEngine()
    if cfg_over:
        eng.cfg = {**eng.cfg, **cfg_over}
    fam = "idrbt" if fmt and fmt.get("format") == "idrbt" else "cts2010"
    flds = fields if fields is not None else good_fields(fam)
    from validation.rules_base import QualityMetrics

    q = QualityMetrics(width_px=1600, height_px=800, laplacian_var=200.0, glare_frac=0.0, skew_deg=0.0)
    ctx = eng.context(mode, flds, TODAY, q, None, cheque_format=fmt, geometry=geom if geom is not None else geometry(),
                      image_size=(1669, 844))
    checks = eng.run(ctx)
    d = decide(checks, flds, risk_band(checks), list(eng.cfg["critical_fields"][mode]))
    return checks, d


def by(checks: list) -> dict:
    return {c.rule_id: c for c in checks}


# ------------------------------------------------------------------ classification
def test_every_rule_has_a_scope_and_applicability_text() -> None:
    checks, _ = run(CTS)
    assert {c.rule_id for c in checks} == {cls.id for cls in CATALOGUE}
    for c in checks:
        assert c.scope in ("universal", "cts2010", "idrbt") and c.applicability, c.rule_id
    scopes = {cls.id: cls.scope for cls in CATALOGUE}
    assert {k for k, v in scopes.items() if v == "cts2010"} == {"EX-06", "CT-01"}
    assert {k for k, v in scopes.items() if v == "idrbt"} == {"ID-01", "ID-02"}


def test_cts_rules_do_not_run_on_idrbt_and_vice_versa() -> None:
    c_cts, _ = run(CTS)
    c_id, _ = run(IDRBT)
    for rid in ("EX-06", "CT-01"):
        assert by(c_cts)[rid].outcome != "not_applicable" and by(c_id)[rid].outcome == "not_applicable"
    for rid in ("ID-01",):
        assert by(c_id)[rid].outcome != "not_applicable" and by(c_cts)[rid].outcome == "not_applicable"
    assert "IDRBT only" in by(c_cts)["ID-01"].applicability and "this cheque is cts2010" in by(c_cts)["ID-01"].reason


@pytest.mark.parametrize("fmt", [UNKNOWN, UNAVAILABLE])
def test_format_specific_rules_are_not_checked_when_format_unknown(fmt: dict) -> None:
    checks, d = run(fmt)
    for rid in ("EX-06", "CT-01", "ID-01", "ID-02"):
        assert by(checks)[rid].outcome == "not_checked", rid  # never pass, never silently CTS-2010
    assert d.outcome == "NEEDS_REVIEW" and any(r.startswith("FM-01") for r in d.reasons)


def test_unknown_format_never_auto_approves_randomised() -> None:
    rng = random.Random(11)
    for _ in range(300):
        fmt = rng.choice([UNKNOWN, UNAVAILABLE, None])
        flds = good_fields()
        for f in rng.sample(list(flds), rng.randint(0, 2)):
            flds[f] = FieldView(state=rng.choice(["confident", "uncertain"]), value=flds[f].value, raw_text=flds[f].raw_text)
        _, d = run(fmt, flds, mode=rng.choice(["presenting", "paying"]))
        assert d.outcome != "APPROVED"


# ------------------------------------------------------------------ both formats: clean cheques
def test_clean_cts_cheque_is_approved_with_cts_rules_passing() -> None:
    checks, d = run(CTS)
    b = by(checks)
    assert d.outcome == "APPROVED" and d.step == 7, d
    assert b["EX-06"].outcome == "pass" and b["CT-01"].outcome == "pass" and b["EX-05"].outcome == "pass"


def test_clean_idrbt_cheque_is_approved_without_cts_assumptions() -> None:
    checks, d = run(IDRBT)
    b = by(checks)
    assert d.outcome == "APPROVED" and d.step == 7, d
    assert b["EX-06"].outcome == "not_applicable" and b["CT-01"].outcome == "not_applicable"
    assert b["ID-01"].outcome == "pass" and b["EX-05"].outcome == "pass"


# ------------------------------------------------------------------ format-specific failures
def test_idrbt_layout_vs_ifsc_mismatch_goes_to_review_and_is_explained() -> None:
    f = good_fields("idrbt")
    f["ifsc"] = conf("CNRB0002854")
    checks, d = run(IDRBT, f)
    c = by(checks)["ID-01"]
    assert c.outcome == "fail_verified" and c.details["expected_prefix"] == "UTIB"
    assert d.outcome == "NEEDS_REVIEW" and d.deciding_rule == "ID-01"
    f["ifsc"] = conf("CNRB0002854", state="uncertain")
    assert by(run(IDRBT, f)[0])["ID-01"].outcome == "fail_unverified"  # not confident -> never verified


def test_micr_layout_not_seen_on_format_is_a_failure() -> None:
    f = good_fields("idrbt")
    f["micr_line"] = conf({"layout": "synthetic_v1", "cheque_number": "1", "micr_code": "1", "bank_code": "703"})
    c = by(run(IDRBT, f)[0])["EX-05"]
    assert c.outcome == "fail_verified" and "not one observed on idrbt" in c.reason


def test_arrangement_violation_is_never_verified() -> None:
    checks, d = run(CTS, geom=geometry(arrangement_ok=False))
    c = by(checks)["CT-01"]
    assert c.outcome == "fail_unverified" and d.outcome == "NEEDS_REVIEW"


def test_arrangement_ignores_template_fallback_boxes() -> None:
    g = {k: {**v, "source": "template_fallback"} for k, v in geometry(arrangement_ok=False).items()}
    c = by(run(CTS, geom=g)[0])["CT-01"]
    assert c.outcome == "not_checked"  # template boxes prove nothing either way


# ------------------------------------------------------------------ uncertain and missing fields
def test_uncertain_amount_mismatch_is_unverified_review_not_reject() -> None:
    f = good_fields()
    f["amount_figures"] = conf(150_001_00, "1,50,001", state="uncertain")
    checks, d = run(CTS, f)
    assert by(checks)["EX-01"].outcome == "fail_unverified" and d.outcome == "NEEDS_REVIEW" and d.step == 4


def test_stale_with_uncertain_date_reviews_but_confident_date_rejects() -> None:
    f = good_fields()
    f["date"] = conf("2025-01-10", "10012025", state="uncertain")
    _, d = run(CTS, f)
    assert d.outcome == "NEEDS_REVIEW" and d.step == 4
    f["date"] = conf("2025-01-10", "10012025")
    checks, d = run(CTS, f)
    assert by(checks)["RL-01"].outcome == "fail_verified" and d.outcome == "REJECTED" and d.step == 2


def test_postdated_confident_holds_uncertain_reviews() -> None:
    f = good_fields()
    f["date"] = conf("2027-01-15", "15012027")
    _, d = run(IDRBT, {**good_fields("idrbt"), "date": f["date"]})
    assert d.outcome == "ON_HOLD" and d.release_date == "2027-01-15"
    _, d = run(IDRBT, {**good_fields("idrbt"), "date": conf("2027-01-15", "15012027", state="uncertain")})
    assert d.outcome == "NEEDS_REVIEW"


@pytest.mark.parametrize("missing", ["date", "amount_words", "micr_line", "payee"])
def test_missing_critical_field_routes_to_review(missing: str) -> None:
    for fmt, fam in ((CTS, "cts2010"), (IDRBT, "idrbt")):
        f = good_fields(fam)
        f[missing] = FieldView(state="not_detected")
        checks, d = run(fmt, f)
        assert d.outcome == "NEEDS_REVIEW" and d.step == 4, (fam, missing, d)
        assert any(r.startswith(f"field:{missing}") for r in d.reasons)


def test_no_rule_reports_fail_verified_on_non_confident_inputs() -> None:
    """Every field uncertain: whatever fails must be fail_unverified (except IQ-01/SG-01, which use no OCR field)."""
    for fmt in (CTS, IDRBT):
        fam = "idrbt" if fmt is IDRBT else "cts2010"
        f = {k: FieldView(state="uncertain", value=v.value, raw_text=v.raw_text) for k, v in good_fields(fam).items()}
        f["date"] = FieldView(state="uncertain", value="2024-01-01", raw_text="01012024")  # stale
        f["ifsc"] = FieldView(state="uncertain", value="ZZZZ0000001", raw_text="ZZZZ0000001")
        f["micr_line"] = FieldView(state="uncertain", value={"layout": "synthetic_v1", "bank_code": "999"}, raw_text="x")
        checks, d = run(fmt, f)
        assert not [c.rule_id for c in checks if c.outcome == "fail_verified" and c.depends_on], fam
        assert d.outcome == "NEEDS_REVIEW"


def test_required_check_that_cannot_run_reviews_optional_does_not() -> None:
    _, d = run(CTS, mode="paying")  # no bank configured -> AC-* required not_checked
    assert d.outcome == "NEEDS_REVIEW" and any("required check not done" in r for r in d.reasons)
    checks, d = run(CTS)
    assert by(checks)["RL-03"].outcome == "not_checked" and by(checks)["RL-03"].requirement == "optional"
    assert d.outcome == "APPROVED"


def test_not_applicable_rules_do_not_add_risk() -> None:
    c_id, _ = run(IDRBT)
    c_cts, _ = run(CTS)
    assert risk_band(c_id).band == risk_band(c_cts).band
    assert all(c.outcome == "not_applicable" for c in c_id if c.scope == "cts2010")


# ------------------------------------------------------------------ explanations
def test_explanation_has_rule_outcome_evidence_inputs_and_applicability() -> None:
    f = good_fields("idrbt")
    f["ifsc"] = conf("CNRB0002854")
    checks, d = run(IDRBT, f)
    cdicts = [{**c.model_dump(), "details": c.details} for c in checks]
    fdicts = {k: v.model_dump() for k, v in f.items()}
    e = explain(d.model_dump(), cdicts, fdicts, IDRBT)
    assert e["format"]["format"] == "idrbt" and e["decision"]["outcome"] == "NEEDS_REVIEW"
    assert "needs review" in e["decision"]["step_meaning"]
    t = next(t for t in e["decision"]["triggers"] if t["key"] == "ID-01")
    ch = t["check"]
    assert ch["outcome"] == "fail_verified" and ch["scope"] == "idrbt" and "IDRBT only" in ch["applicability"]
    assert ch["source_fields"]["ifsc"]["value"] == "CNRB0002854" and ch["source_fields"]["ifsc"]["state"] == "confident"
    assert ch["evidence"]["expected_prefix"] == "UTIB"
    assert {"EX-06", "CT-01"} <= set(e["summary"]["not_applicable"])
    assert [c["rule_id"] for c in e["checks_by_scope"]["cts2010"]] == ["EX-06", "CT-01"]


def test_explanation_of_rejection_names_return_reason_and_field() -> None:
    f = good_fields()
    f["date"] = conf("2025-01-10", "10012025")
    checks, d = run(CTS, f)
    e = explain(d.model_dump(), [{**c.model_dump()} for c in checks], {k: v.model_dump() for k, v in f.items()}, CTS)
    t = e["decision"]["triggers"][0]
    assert e["decision"]["return_reasons"] == ["cheque is stale (out of date)"]
    assert t["check"]["rule_id"] == "RL-01" and t["check"]["source_fields"]["date"]["raw_text"] == "10012025"


def test_explanation_for_uncertain_critical_field() -> None:
    f = good_fields()
    f["payee"] = FieldView(state="uncertain", value="RAVI KUMR", raw_text="Ravi Kumr", confidence=0.41)
    checks, d = run(CTS, f)
    e = explain(d.model_dump(), [c.model_dump() for c in checks], {k: v.model_dump() for k, v in f.items()}, CTS)
    t = next(t for t in e["decision"]["triggers"] if t["key"] == "field:payee")
    assert t["field"]["state"] == "uncertain" and t["field"]["confidence"] == 0.41
