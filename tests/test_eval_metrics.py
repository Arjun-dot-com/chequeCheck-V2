"""Tests for the evaluation harness (metrics, silent errors, group separation, pred schema)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from eval.metrics import canonical, cer, ece, evaluate_group, levenshtein
from eval.run_eval import run
from eval.schema import ChequePrediction, FieldPrediction
from synth.schema import ChequeGT, FieldGT

REPO = Path(__file__).resolve().parents[1]
CFG = {
    "text_fields": ["payee", "amount_figures", "date"],
    "normalised_fields": {"amount_paise": "amount_figures", "date_iso": "date"},
    "critical_fields": ["payee", "amount_figures", "amount_paise", "date", "date_iso"],
    "ece_bins": 10,
}


def _gt(image_id: str, group: str = "synthetic", payee: str = "Ravi Kumar") -> ChequeGT:
    return ChequeGT(image_id=image_id, image_path=f"{image_id}.jpg", group=group, fields={  # type: ignore[arg-type]
        "payee": FieldGT(text=payee, handwritten=True, font="Caveat"),
        "amount_figures": FieldGT(text="1,25,000/-", normalised={"amount_paise": 12_500_000}),
        "date": FieldGT(text="25112026", normalised={"date_iso": "2026-11-25"}),
    })


def test_string_metrics() -> None:
    assert levenshtein("kitten", "sitting") == 3
    assert cer("", "abcd") == 1.0
    assert cer("abcd", "abcd") == 0.0
    assert canonical("  ravi   kumar ", "payee") == "RAVI KUMAR"
    assert canonical("25/11/2026", "date") == "25112026"


def test_ece() -> None:
    assert ece([], []) is None
    assert ece([1.0, 1.0], [True, True]) == pytest.approx(0.0)
    assert ece([0.9, 0.9], [False, False]) == pytest.approx(0.9)


def test_silent_errors_coverage_and_missing() -> None:
    gts = [_gt("a"), _gt("b"), _gt("c"), _gt("d")]
    preds = {
        # correct + confident
        "a": ChequePrediction(image_id="a", pipeline="t", fields={
            "payee": FieldPrediction(state="confident", value="RAVI KUMAR", confidence=0.95),
            "amount_figures": FieldPrediction(state="confident", value="1,25,000/-", normalised={"amount_paise": 12_500_000}, confidence=0.9),
        }),
        # wrong + confident -> silent errors (payee, amount text, amount_paise)
        "b": ChequePrediction(image_id="b", pipeline="t", fields={
            "payee": FieldPrediction(state="confident", value="Ravi Kumari", confidence=0.9),
            "amount_figures": FieldPrediction(state="confident", value="1,26,000/-", normalised={"amount_paise": 12_600_000}, confidence=0.9),
        }),
        # wrong but uncertain -> NOT a silent error
        "c": ChequePrediction(image_id="c", pipeline="t", fields={
            "payee": FieldPrediction(state="uncertain", value="Rav Kumar", confidence=0.4),
        }),
        # "d" missing entirely
    }
    g = evaluate_group(gts, preds, CFG)
    payee = g["fields"]["payee"]
    assert payee["n"] == 4
    assert payee["exact_match"] == pytest.approx(0.25)
    assert payee["coverage"] == pytest.approx(0.5)
    assert payee["accuracy_when_confident"] == pytest.approx(0.5)
    assert payee["silent_error_rate"] == pytest.approx(0.25)
    assert payee["states"] == {"confident": 2, "uncertain": 1, "not_detected": 1}
    assert payee["exact_by_font"] == {"Caveat": pytest.approx(0.25)}
    assert g["normalised"]["amount_paise"]["exact_match"] == pytest.approx(0.25)
    assert g["normalised"]["amount_paise"]["silent_error_rate"] == pytest.approx(0.25)
    assert g["normalised"]["date_iso"]["detected_rate"] == 0.0
    assert g["missing_predictions"] == 1
    assert g["cheque_level"]["silent_error_cheque_rate"] == pytest.approx(0.25)


def test_groups_reported_separately_never_averaged(tmp_path: Path) -> None:
    gt_syn, gt_print = tmp_path / "syn.jsonl", tmp_path / "print.jsonl"
    gt_syn.write_text(_gt("s1").model_dump_json() + "\n", encoding="utf-8")
    gt_print.write_text(_gt("p1", group="printout").model_dump_json() + "\n", encoding="utf-8")
    pred = tmp_path / "preds.jsonl"
    pred.write_text("\n".join([
        ChequePrediction(image_id="s1", pipeline="t", fields={"payee": FieldPrediction(state="confident", value="Ravi Kumar")}).model_dump_json(),
        ChequePrediction(image_id="p1", pipeline="t", fields={"payee": FieldPrediction(state="confident", value="nope")}).model_dump_json(),
    ]) + "\n", encoding="utf-8")
    rep = run(pred, [gt_syn, gt_print], tmp_path / "rep", REPO / "config" / "eval.yaml")
    assert set(rep["groups"]) == {"synthetic", "public", "printout"}
    assert rep["groups"]["public"] is None
    assert rep["groups"]["synthetic"]["fields"]["payee"]["exact_match"] == 1.0
    assert rep["groups"]["printout"]["fields"]["payee"]["exact_match"] == 0.0
    flat = json.dumps(rep)
    assert "overall" not in flat and "average" not in flat
    md = (tmp_path / "rep" / "report.md").read_text(encoding="utf-8")
    assert "## Group: synthetic" in md and "## Group: printout" in md and "never averaged" in md


def test_prediction_schema_rules() -> None:
    with pytest.raises(ValidationError):
        FieldPrediction(state="confident", value="x", confidence=100.0)  # V1-style 100 is not a probability
    with pytest.raises(ValidationError):
        FieldPrediction(state="not_detected", value="x")
    with pytest.raises(ValidationError):
        FieldPrediction(state="confident", value="1.5", normalised={"amount_paise": 1.5})  # type: ignore[dict-item]
    with pytest.raises(ValidationError):
        FieldPrediction(state="probably")  # type: ignore[arg-type]
    ok = FieldPrediction(state="uncertain", value="x", confidence=0.3, calibrated="synthetic_only")
    assert ok.calibrated == "synthetic_only"
