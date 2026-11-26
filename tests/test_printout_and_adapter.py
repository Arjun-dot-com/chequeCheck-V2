"""Tests for the printout loader, blank templates and V1 adapter normalisation (no model loading)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from eval.v1_adapter import V1_TO_V2, V1_UNSUPPORTED, normalise_v1_field
from synth.blank_templates import CSV_COLUMNS
from synth.printout_loader import load_printout
from synth.schema import YOLO_CLASSES, ChequeGT

REPO = Path(__file__).resolve().parents[1]


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        wr.writeheader()
        for r in rows:
            wr.writerow({c: r.get(c, "") for c in CSV_COLUMNS})


def test_printout_loader(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    cv2.imwrite(str(photos / "tpl_00.jpg"), np.full((40, 80, 3), 255, np.uint8))
    cv2.imwrite(str(photos / "tpl_01.jpg"), np.full((40, 80, 3), 255, np.uint8))
    base = {"bank_name": "Kaveri Lantern Bank", "ifsc": "XKLB0123456", "account_number": "123456789012",
            "cheque_number": "000123", "micr_code": "400701002"}
    _write_csv(tmp_path / "labels.csv", [
        {**base, "template_id": "tpl_00", "photo_file": "tpl_00.jpg", "payee": "Ravi  Kumar",
         "amount_words": "Rupees One Lakh Only", "amount_figures": "1,00,000/-", "date_ddmmyyyy": "25-11-2026"},
        {**base, "template_id": "tpl_01", "photo_file": "tpl_01.jpg", "amount_figures": "500/-", "amount_paise": "60000"},  # mismatch
        {**base, "template_id": "tpl_02", "photo_file": "missing.jpg"},
    ])
    out = tmp_path / "gt" / "gt.jsonl"
    rep = load_printout(tmp_path / "labels.csv", photos, out)
    assert rep.loaded == 1 and len(rep.skipped) == 2
    rec = ChequeGT.model_validate_json(out.read_text(encoding="utf-8").splitlines()[0])
    assert rec.group == "printout" and rec.boxes == {}
    assert rec.fields["amount_figures"].normalised["amount_paise"] == 10_000_000
    assert rec.fields["date"].normalised["date_iso"] == "2026-11-25"
    assert rec.fields["payee"].normalised["payee"] == "RAVI KUMAR"
    assert (out.parent / rec.image_path).resolve() == (photos / "tpl_00.jpg").resolve()


def test_printout_loader_keeps_invalid_calendar_date_as_text(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    cv2.imwrite(str(photos / "p.jpg"), np.full((40, 80, 3), 255, np.uint8))
    base = {"bank_name": "B", "ifsc": "XKLB0123456", "account_number": "1", "cheque_number": "2", "micr_code": "3"}
    _write_csv(tmp_path / "labels.csv", [
        {**base, "template_id": "tpl_00", "photo_file": "p.jpg", "payee": "A", "amount_figures": "500/-", "date_ddmmyyyy": "31042046"},
        {**base, "template_id": "tpl_01", "photo_file": "p.jpg", "date_ddmmyyyy": "3104204"},  # 7 digits: still rejected
    ])
    out = tmp_path / "gt.jsonl"
    rep = load_printout(tmp_path / "labels.csv", photos, out)
    assert rep.loaded == 1 and len(rep.skipped) == 1
    rec = ChequeGT.model_validate_json(out.read_text(encoding="utf-8").splitlines()[0])
    assert rec.fields["date"].text == "31042046" and rec.fields["date"].normalised["date_iso"] is None
    assert rec.flags["date_flag"] == "invalid_calendar_date:31042046"


@pytest.mark.skipif(not (REPO / "data" / "fonts" / "handwriting").is_dir(), reason="fonts missing")
def test_blank_templates_render_and_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from synth import blank_templates

    monkeypatch.chdir(REPO)  # config uses repo-relative font paths
    blank_templates.main(["--n", "3", "--out", str(tmp_path)])
    metas = json.loads((tmp_path / "templates.json").read_text(encoding="utf-8"))
    assert [m["template_id"] for m in metas] == ["tpl_00", "tpl_01", "tpl_02"]
    import pymupdf

    with pymupdf.open(str(tmp_path / "blank_cheques.pdf")) as doc:
        assert doc.page_count == 2  # 2 per page
    rows = list(csv.DictReader(open(tmp_path / "labels.csv", encoding="utf-8")))
    assert rows[0]["ifsc"] == metas[0]["ifsc"] and rows[0]["payee"] == "" and rows[0]["amount_paise"] == ""
    # a second run must not overwrite a sheet you may have filled in
    blank_templates.main(["--n", "3", "--out", str(tmp_path)])
    assert (tmp_path / "labels.template.csv").is_file()


def test_v1_mapping_targets_v2_fields() -> None:
    allowed = set(YOLO_CLASSES) | {"cheque_number"}
    assert set(V1_TO_V2.values()) <= allowed
    assert set(V1_UNSUPPORTED) <= set(YOLO_CLASSES)
    assert not set(V1_UNSUPPORTED) & set(V1_TO_V2.values())


def test_v1_normalisation() -> None:
    assert normalise_v1_field("amount_figures", "1,25,000/-")[0] == {"amount_paise": 12_500_000}
    assert normalise_v1_field("amount_figures", "one lakh")[0] == {"amount_paise": None}
    assert normalise_v1_field("date", "25/11/2026")[0] == {"date_iso": "2026-11-25"}
    assert normalise_v1_field("date", "31022026")[0] == {"date_iso": None}
    assert normalise_v1_field("cheque_number", "No. 000123")[0] == {"cheque_number": "000123"}
    assert normalise_v1_field("cheque_number", "12345")[0] == {"cheque_number": None}
    norm, steps = normalise_v1_field("payee", "Ravi")
    assert norm == {} and steps == []
