"""Phase 5: multi-format detection helpers, MICR layouts and CTS-2010 regression."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from cv_core.readers.micr import parse_micr

REPO = Path(__file__).resolve().parents[1]


def test_micr_layout_without_account_field() -> None:
    p, err = parse_micr("⑈120613⑈ 500015048⑆ 31")
    assert err is None and p["layout"] == "india_cts_no_account" and p["account_short"] is None
    assert p["cheque_number"] == "120613" and p["micr_code"] == "500015048" and p["txn_code"] == "31"
    # existing layouts unchanged
    assert parse_micr("⑆123456⑆ ⑈400701002⑈ 548146 31")[0]["layout"] == "synthetic_v1"
    assert parse_micr("⑈123456⑈ 400701002⑆ 548146⑈ 31")[0]["account_short"] == "548146"
    # a line missing its transaction code is NOT completed by guessing
    assert parse_micr("⑈120613⑈ 500015048⑆")[0] is None


def test_ifsc_parser_handles_printed_labels_without_guessing() -> None:
    from cv_core.readers.printed import parse_ifsc

    assert parse_ifsc("UTIB0000426").ifsc == "UTIB0000426"  # plain CTS-2010 crop unchanged
    assert parse_ifsc("IFS CODE - UTIB0000426").ifsc == "UTIB0000426"
    p = parse_ifsc("RTGS / NEFT IFSC Code : ICIC0006308")
    assert p.ok and p.ifsc == "ICIC0006308" and any("label" in c for c in p.corrections)
    # two different valid codes in one crop: refuse rather than pick one
    amb = parse_ifsc("UTIB0000426 ICIC0006308")
    assert not amb.ok and "ambiguous" in amb.reason
    assert not parse_ifsc("IFSC CODE").ok


def test_iou_and_stress_transform_consistent() -> None:
    from eval.detector_benchmark import iou, stress

    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0 and iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    img = np.full((400, 800, 3), 200, np.uint8)
    cv2.rectangle(img, (100, 100), (300, 200), (0, 0, 0), -1)
    out, b = stress(img, {"x": [[100, 100, 300, 200]]}, np.random.default_rng(1))
    x1, y1, x2, y2 = (int(round(v)) for v in b["x"][0])
    patch = out[y1 + 3:y2 - 3, x1 + 3:x2 - 3]
    assert patch.size and patch.mean() < 30  # the transformed GT box lands on the moved black block


def test_registration_recovers_a_known_shift() -> None:
    from eval.idrbt_boxes import _edges, translation

    rng = np.random.default_rng(3)
    ref = np.full((800, 1600), 230, np.uint8)
    for _ in range(60):
        x, y = int(rng.integers(0, 1500)), int(rng.integers(0, 760))
        cv2.putText(ref, "PRINT", (x, y + 30), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 20, 3)
    moved = np.full_like(ref, 230)
    moved[24:, 40:] = ref[:-24, :-40]  # content moved right 40, down 24
    dx, dy, _ = translation(_edges(ref), moved)
    assert abs(dx + 40) <= 4 and abs(dy + 24) <= 4  # shift that maps the scan back onto the reference


def test_ink_box_ignores_specks() -> None:
    from eval.idrbt_boxes import _ink_box

    m = np.zeros((100, 300), np.uint8)
    m[40:60, 50:200] = 255
    m[5, 5] = 255  # speck
    assert _ink_box(m, 10, 20, 20) == [60.0, 60.0, 210.0, 80.0]
    assert _ink_box(np.zeros((10, 10), np.uint8), 0, 0, 5) is None


def test_idrbt_split_is_deterministic_and_writer_disjoint_for_axis() -> None:
    if not (REPO / "datasets" / "idrbt" / "annotations" / "labels.csv").is_file():
        pytest.skip("IDRBT not present")
    from eval.idrbt_fields import AXIS_TEST_WRITERS, idrbt_split

    a, b = idrbt_split(), idrbt_split()
    assert [r["cheque_no"] for r in a["test"]] == [r["cheque_no"] for r in b["test"]]
    tr, te = {r["cheque_no"] for r in a["train"]}, {r["cheque_no"] for r in a["test"]}
    assert not tr & te and len(tr | te) == 112
    axis_train_writers = {r["writer1_id"] for r in a["train"] if r["bank"] == "AXIS BANK"}
    assert not axis_train_writers & AXIS_TEST_WRITERS
    assert {r["bank"] for r in a["test"]} == {"AXIS BANK", "CANARA BANK", "ICICI BANK", "SYNDICATE BANK"}


def test_cts2010_detector_regression() -> None:
    """The ACTIVE detector must keep CTS-2010 performance on held-out synthetic leaves with ground-truth boxes."""
    gt = REPO / "data" / "synth" / "v1" / "test" / "gt.jsonl"
    if not gt.is_file():
        pytest.skip("synthetic test split not present")
    try:
        from eval.detector_benchmark import run
        res = run(12, None, False)["results"]["original"]
    except FileNotFoundError as exc:
        pytest.skip(f"no active detector: {exc}")
    for cls, m in res.items():
        floor = 0.9 if cls == "micr_line" else 0.95
        assert m["recall@0.5"] >= floor, (cls, m)
        assert (m["median_iou"] or 0) >= 0.8, (cls, m)
        assert m["template_fallback"] == 0, (cls, m)


def test_semi_automatic_boxes_are_labelled_as_such() -> None:
    p = REPO / "datasets" / "idrbt" / "annotations" / "boxes.json"
    if not p.is_file():
        pytest.skip("IDRBT boxes not built")
    boxes = json.loads(p.read_text(encoding="utf-8"))
    assert len(boxes) == 112
    assert all("assistant-generated" in v["method"] for v in boxes.values())  # never mistaken for human labels
