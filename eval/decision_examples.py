"""Decision explanation examples (Phase 7): fictional field values (no real cheque data) run through the REAL rules
engine, decision engine and explanation builder, for both formats and every precedence step.

    python -m eval.decision_examples      # -> docs/examples/decisions/<case>.json + docs/examples/decisions/README.md
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from validation.engine import RulesEngine, decide, risk_band
from validation.explain import explain
from validation.rules_base import BankAnswer, FieldView, QualityMetrics

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "decisions"
TODAY = dt.date(2026, 12, 2)
FMT = {
    "cts2010": {"status": "identified", "format": "cts2010_synthetic", "layout": "cts2010_synthetic/nilgiri_meridian_bank",
                "similarity": 0.91, "margin": 0.33, "index_version": "format-index-20261202", "selection": "automatic"},
    "idrbt": {"status": "identified", "format": "idrbt", "layout": "idrbt/axis", "similarity": 0.88, "margin": 0.29,
              "index_version": "format-index-20261202", "selection": "automatic"},
    "unknown": {"status": "unknown", "format": "unknown", "layout": "idrbt/canara", "similarity": 0.52, "margin": 0.04,
                "reasons": ["best similarity 0.52 below 0.60"], "selection": "automatic"},
}


def fv(value: object, raw: str, state: str = "confident", conf: float = 0.96, source: str = "detector") -> FieldView:
    return FieldView(state=state, value=value, raw_text=raw, confidence=conf, source=source)  # type: ignore[arg-type]


def base_fields(fam: str) -> dict[str, FieldView]:
    if fam == "idrbt":
        micr = {"layout": "india_cts", "cheque_number": "100200", "micr_code": "560211999", "bank_code": "211",
                "city_code": "560", "branch_code": "999", "account_short": "123456", "txn_code": "29"}
        ifsc = "UTIB0009999"
    else:
        micr = {"layout": "synthetic_v1", "cheque_number": "441596", "micr_code": "751703915", "bank_code": "703",
                "city_code": "751", "branch_code": "915", "account_short": "445948", "txn_code": "11"}
        ifsc = "XNMB0588338"
    return {"payee": fv("ASHA VERMA", "Asha Verma"), "amount_words": fv(4_500_000, "Forty five thousand only"),
            "amount_figures": fv(4_500_000, "45,000/-"), "date": fv("2026-11-28", "28112026"),
            "ifsc": fv(ifsc, ifsc), "account_number": fv("000123456789", "000123456789"),
            "micr_line": fv(micr, "micr (optical)"), "signature": fv(None, "", conf=0.0)}


GEOM = {k: {"box": v, "source": "detector"} for k, v in {
    "payee": [100, 200, 900, 260], "amount_words": [100, 300, 1100, 360], "amount_figures": [1300, 320, 1550, 380],
    "date": [1250, 80, 1580, 140], "signature": [1150, 500, 1500, 620], "micr_line": [350, 700, 1150, 760]}.items()}
GOOD_Q = QualityMetrics(width_px=1600, height_px=760, laplacian_var=180.0, glare_frac=0.01, skew_deg=0.4)


class FictionalBank:
    """In-memory bank for the paying-mode examples (fictional account)."""

    def __init__(self, pp_amount: int) -> None:
        self.pp_amount = pp_amount

    def account(self, number: str) -> BankAnswer:
        return BankAnswer(available=True, data={"status": "active"})

    def cheque_status(self, number: str, cheque_no: str, exclude_ref: str | None = None) -> BankAnswer:
        return BankAnswer(available=True, data={"issued": True, "stopped": False, "presented_before": False})

    def balance(self, number: str) -> BankAnswer:
        return BankAnswer(available=True, data={"balance_paise": 90_000_000})

    def positive_pay(self, number: str, cheque_no: str) -> BankAnswer:
        return BankAnswer(available=True, data={"amount_paise": self.pp_amount, "date": "2026-11-28", "payee": "ASHA VERMA"})

    def history(self, number: str) -> BankAnswer:
        return BankAnswer(available=True, data={"items": [{"amount_paise": 4_000_000, "payee": "ASHA VERMA"}] * 5})


def case(name: str, title: str, fam: str, mode: str = "presenting", over: dict | None = None, q: QualityMetrics = GOOD_Q,
         bank: object | None = None, signature: dict | None = None) -> dict:
    eng = RulesEngine()
    fields = {**base_fields("idrbt" if fam == "idrbt" else "cts2010"), **(over or {})}
    ctx = eng.context(mode, fields, TODAY, q, bank, cheque_ref="example", signature=signature, cheque_format=FMT[fam],  # type: ignore[arg-type]
                      geometry=GEOM, image_size=(1669, 844))
    checks = eng.run(ctx)
    risk = risk_band(checks)
    if any(c.rule_id == "IQ-01" and c.failed for c in checks):
        checks = [c for c in checks if c.rule_id == "IQ-01"]  # the pipeline stops at the quality stage
    d = decide(checks, fields, risk, list(eng.cfg["critical_fields"][mode]))
    exp = explain(d.model_dump(), [c.model_dump() for c in checks], {k: v.model_dump() for k, v in fields.items()}, FMT[fam])
    return {"case": name, "title": title, "format": fam, "mode": mode, "rules_version": eng.version,
            "decision": d.model_dump(), "risk": risk.model_dump(), "explanation": exp}


SIG_MATCH = {"status": "ok", "band": "match", "distance": 0.01, "crop_source": "detector"}


def cases() -> list[dict]:
    return [
        case("cts_approved", "CTS-2010, everything confident and passing", "cts2010"),
        case("idrbt_approved", "IDRBT, everything confident; CTS-2010-only rules not applicable", "idrbt"),
        case("unknown_format_review", "Layout not identified: never approved automatically", "unknown"),
        case("recapture_blur", "Image too blurred: recapture before any decision", "idrbt",
             q=QualityMetrics(width_px=1600, height_px=760, laplacian_var=6.0, glare_frac=0.01, skew_deg=0.4)),
        case("cts_stale_rejected", "CTS-2010, confident date older than 3 months: verified hard failure", "cts2010",
             over={"date": fv("2026-06-10", "10062026")}),
        case("idrbt_postdated_hold", "IDRBT, confident future date: on hold until that date", "idrbt",
             over={"date": fv("2027-01-15", "15012027")}),
        case("idrbt_stale_uncertain_review", "IDRBT, old date but the date read is uncertain: review, not reject", "idrbt",
             over={"date": fv("2026-06-10", "10062026", state="uncertain", conf=0.42)}),
        case("cts_amount_mismatch_review", "CTS-2010, words and figures disagree: always a human", "cts2010",
             over={"amount_figures": fv(4_800_000, "48,000/-", state="uncertain", conf=0.55)}),
        case("idrbt_layout_ifsc_mismatch_review", "IDRBT Axis layout but the IFSC belongs to another bank", "idrbt",
             over={"ifsc": fv("CNRB0009999", "CNRB0009999")}),
        case("missing_micr_review", "MICR line not found: critical field missing", "idrbt",
             over={"micr_line": FieldView(state="not_detected")}),
        case("paying_positive_pay_mismatch", "Paying bank: Positive Pay amount differs (all else clean)", "cts2010", mode="paying",
             bank=FictionalBank(pp_amount=4_000_000), signature=SIG_MATCH),
        case("paying_approved", "Paying bank: account, leaf, funds, Positive Pay and signature all pass", "cts2010", mode="paying",
             bank=FictionalBank(pp_amount=4_500_000), signature=SIG_MATCH),
    ]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    rows = ["# Decision explanation examples (Phase 7)", "",
            "Generated by `python -m eval.decision_examples` from FICTIONAL field values run through the real rules engine "
            f"({RulesEngine().version}), decision engine and explanation builder. Each JSON file holds the full explanation "
            "(every check with rule id, outcome, evidence, source field values/state/confidence and format applicability).", "",
            "| case | format | mode | outcome | step | deciding rule | first reason |", "|---|---|---|---|---|---|---|"]
    for c in cases():
        (OUT / f"{c['case']}.json").write_text(json.dumps(c, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
        d = c["decision"]
        rows.append(f"| [{c['title']}]({c['case']}.json) | {c['format']} | {c['mode']} | **{d['outcome']}** | {d['step']} | "
                    f"{d['deciding_rule']} | {(d['reasons'] or [''])[0][:110].replace('|', '/')} |")
        print(f"{c['case']:36} {d['outcome']:13} step {d['step']} {d['deciding_rule']}")
    (OUT / "README.md").write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
