"""Printout preparation: byte-exact page extraction, template matching on printed zones, labels.csv filling."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from eval import printout_prep as pp

W, H = 2386, 1087  # 300 DPI template size


def _template(seed: int, micr_text: str) -> np.ndarray:
    """A fake leaf: random printed shapes/text in the printed zones (bank block, IFSC, A/c, MICR)."""
    rng = np.random.default_rng(seed)
    img = np.full((H, W), 245, np.uint8)
    regions = pp._profile_regions()
    for z in ("bank_block", "ifsc", "account_number"):
        x1, y1, x2, y2 = pp._zone_px(regions[z], W, H)
        for _ in range(12):
            x, y = int(rng.integers(x1, x2 - 60)), int(rng.integers(y1 + 30, y2))
            cv2.putText(img, "".join(rng.choice(list("ABCDEFGHKLMNPRSTXZ0123456789"), 4)), (x, y),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, 20, 3)
    x1, y1, x2, y2 = pp._zone_px(regions["micr_line"], W, H)
    cv2.putText(img, micr_text, (x1 + 20, y2 - 25), cv2.FONT_HERSHEY_DUPLEX, 2.2, 10, 5)
    return img


def _photo(tpl: np.ndarray) -> np.ndarray:
    """Simulate a scan: perspective warp, downscale to ~1280 px wide, slight blur."""
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    dst = np.float32([[30, 20], [W - 10, 45], [W - 40, H - 5], [15, H - 30]])
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(tpl, M, (W, H), borderValue=255)
    small = cv2.resize(warped, (1280, round(H * 1280 / W)), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (3, 3), 0)


@pytest.fixture()
def setup(tmp_path: Path) -> tuple[Path, Path, list[dict]]:
    tpl_dir, photos = tmp_path / "templates", tmp_path / "photos"
    tpl_dir.mkdir()
    photos.mkdir()
    # two cheque books: A (two sibling leaves, identical except the MICR cheque number) and B
    a1 = _template(1, "123456 400701002 11")
    a2 = a1.copy()
    x1, y1, x2, y2 = pp._zone_px(pp._profile_regions()["micr_line"], W, H)
    a2[y1:y2, x1:x2] = 245
    cv2.putText(a2, "123457 400701002 11", (x1 + 20, y2 - 25), cv2.FONT_HERSHEY_DUPLEX, 2.2, 10, 5)
    b = _template(2, "999001 700105003 10")
    meta = []
    for tid, img, acct in (("tpl_00", a1, "111"), ("tpl_01", a2, "111"), ("tpl_02", b, "222")):
        cv2.imwrite(str(tpl_dir / f"{tid}.png"), img)
        meta.append({"template_id": tid, "ifsc": "XABC0000001", "account_number": acct, "bank_name": "Bank",
                     "cheque_number": "1", "micr_code": "2", "micr_line": f"⑆{tid}⑆"})
    cv2.imwrite(str(photos / "page_01.jpg"), _photo(a2))   # the SECOND sibling
    cv2.imwrite(str(photos / "page_02.jpg"), _photo(b))
    return tpl_dir, photos, meta


def test_match_picks_book_and_sibling_from_printed_zones(setup) -> None:  # noqa: ANN001
    tpl_dir, photos, meta = setup
    m = {x.page: x for x in pp.match_pages(photos, tpl_dir, meta)}
    assert m[1].template_id == "tpl_01"          # sibling decided by the MICR band
    assert m[1].runner_up_other_group == "tpl_02" and m[1].inliers > 2 * m[1].runner_up_other_group_inliers
    assert m[1].sibling_ncc["tpl_01"] > m[1].sibling_ncc["tpl_00"]
    assert m[2].template_id == "tpl_02"
    assert "tpl_00" in pp.match_table(list(m.values()), meta).split("Templates with no page:")[1]


def test_extract_pages_is_byte_exact(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    jpg = cv2.imencode(".jpg", np.random.default_rng(0).integers(0, 255, (64, 128, 3), dtype=np.uint8))[1].tobytes()
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page(width=300, height=150)
        page.insert_image(page.rect, stream=jpg)
    pdf = tmp_path / "x.pdf"
    doc.save(str(pdf))
    rows = pp.extract_pages(pdf, tmp_path / "out")
    assert [r["file"] for r in rows] == ["page_01.jpg", "page_02.jpg"]
    assert (tmp_path / "out" / "page_01.jpg").read_bytes() == jpg  # no re-encoding


def test_fill_labels_only_sets_photo_file(tmp_path: Path) -> None:
    cols = ["template_id", "photo_file", "bank_name", "ifsc", "account_number", "cheque_number", "micr_code", "micr_line",
            "payee", "amount_words", "amount_figures", "amount_paise", "date_ddmmyyyy", "signatory_name", "writer_id", "notes"]
    p = tmp_path / "labels.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerow({c: "" for c in cols} | {"template_id": "tpl_00", "photo_file": "tpl_00.jpg", "payee": "Already Typed", "notes": "mine"})
        w.writerow({c: "" for c in cols} | {"template_id": "tpl_01", "photo_file": "tpl_01.jpg"})
    meta = [{"template_id": t, "bank_name": "B", "ifsc": "XABC0000001", "account_number": "1", "cheque_number": "2",
             "micr_code": "3", "micr_line": "⑆2⑆ ⑈3⑈"} for t in ("tpl_00", "tpl_01")]
    match = pp.PageMatch(page=7, file="page_07.jpg", template_id="tpl_00", inliers=99, runner_up="tpl_01", runner_up_inliers=90,
                         runner_up_other_group=None, runner_up_other_group_inliers=0, sibling_ncc={}, flags=["micr_ambiguous(x)"])
    rep = pp.fill_labels(p, [match], meta)
    rows = {r["template_id"]: r for r in csv.DictReader(open(p, encoding="utf-8"))}
    assert rows["tpl_00"]["photo_file"] == "page_07.jpg" and rows["tpl_00"]["payee"] == "Already Typed"
    assert rows["tpl_00"]["notes"] == "mine"                       # flags never written into user columns
    assert rows["tpl_00"]["micr_line"] == "⑆2⑆ ⑈3⑈"               # printed columns from templates.json
    assert rows["tpl_01"]["photo_file"] == "" and rep["templates_without_page"] == ["tpl_01"]
    json.dumps(rep)
