"""Printout evaluation helpers (the GPU run itself is exercised by `python -m eval.printout_eval`)."""

from __future__ import annotations

from eval.printout_eval import _gt_value, _oracle_views, _rupees
from synth.schema import ChequeGT, FieldGT


def _gt(date_iso: str | None, date_text: str) -> ChequeGT:
    f = {
        "payee": FieldGT(text="K. Ram", handwritten=True, normalised={"payee": "K. RAM"}),
        "amount_words": FieldGT(text="Ten thousand only", handwritten=True, normalised={"amount_paise": 1_000_000}),
        "amount_figures": FieldGT(text="10,000/-", handwritten=True, normalised={"amount_paise": 1_000_000}),
        "date": FieldGT(text=date_text, handwritten=True, normalised={"date_iso": date_iso}),
        "account_number": FieldGT(text="123456789012", normalised={"account_number": "123456789012"}),
        "ifsc": FieldGT(text="XKLB0123456", normalised={"ifsc": "XKLB0123456"}),
        "micr_line": FieldGT(text="x", normalised={"cheque_number": "000123", "micr_code": "400701002"}),
        "signature": FieldGT(text=None, handwritten=True, normalised={}),
    }
    return ChequeGT(image_id="p", image_path="p.jpg", group="printout", split="printout", image_width=10, image_height=5,
                    fields=f, boxes={}, flags={}, generator={"template_id": "tpl_00"})


def test_rupees_indian_grouping_from_integer_paise() -> None:
    assert _rupees(1_000_000) == "₹10,000"
    assert _rupees(749_000_000) == "₹74,90,000"
    assert _rupees(12_345) == "₹123.45"
    assert _rupees(None) == "—"


def test_invalid_written_date_is_unreadable_for_the_oracle() -> None:
    gt = _gt(None, "31042046")
    v = _oracle_views(gt)
    assert v["date"].state == "uncertain" and v["date"].value is None  # never an invented date
    assert _gt_value(gt, "date") == "31042046 (invalid date)"
    ok = _oracle_views(_gt("2046-04-30", "30042046"))
    assert ok["date"].state == "confident" and ok["date"].value == "2046-04-30"
