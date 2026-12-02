"""Controlled preprocessing variants for handwritten amount crops (Phase 5) - DEV data only.

    python -m eval.preprocess_variants

Variants: original crop, greyscale, CLAHE, mild contrast stretch, Otsu threshold. Each is read by the existing
TrOCR-handwritten reader + project parsers (primary path only), and scored as exact integer paise:
  * printout writer 1 (dev) - crops from the active detector;
  * IDRBT TRAIN split (dev for this phase) - crops from the semi-automatic boxes; only rows with a consistent derived
    amount. IDRBT TEST and printout writer 2 are never used here.
Original crops are kept; variants are computed on copies.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]


def variants(crop: np.ndarray) -> dict[str, np.ndarray]:
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)
    lo, hi = np.percentile(g, 2), np.percentile(g, 98)
    stretch = np.clip((g.astype(np.float32) - lo) * 255.0 / max(1.0, hi - lo), 0, 255).astype(np.uint8)
    _, otsu = cv2.threshold(cv2.GaussianBlur(g, (3, 3), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return {"original": crop, "grey": g, "clahe": clahe, "contrast": stretch, "otsu": otsu}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    from cv_core.extraction import ChequeExtractor
    from cv_core.geometry import prepare_image
    from cv_core.readers.amount_figures import parse_amount_figures
    from cv_core.readers.amount_words import parse_amount_words
    from cv_core.readers.htr import combine_lines, line_images, split_lines
    from eval.idrbt_fields import idrbt_split
    from eval.ocr_fields import PHOTOS, load_rows

    ex = ChequeExtractor(store_dir=None)
    samples = []  # (set, field, crop, gt_paise)
    for r in load_rows("dev")[0]:
        img = cv2.imread(str(PHOTOS / r["photo_file"]))
        dets = ex.detector.detect(prepare_image(img, deskew=True))
        for f in ("amount_words", "amount_figures"):
            if f in dets:
                samples.append(("printout_dev", f, dets[f].crop, int(r["amount_paise"])))
    boxes = json.loads((REPO / "datasets" / "idrbt" / "annotations" / "boxes.json").read_text(encoding="utf-8"))
    for r in idrbt_split()["train"]:
        if r["derived_status"] != "consistent":
            continue
        img = cv2.imread(str(REPO / "datasets" / "idrbt" / "images" / r["image_file"]))
        for f in ("amount_words", "amount_figures"):
            b = boxes[r["image_file"]]["boxes"].get(f)
            if b:
                x1, y1, x2, y2 = (int(v) for v in b)
                samples.append(("idrbt_train", f, img[y1:y2, x1:x2], int(r["derived_amount_paise"])))
    res: dict = {}
    for st, f, crop, gt in samples:
        for name, v in variants(crop).items():
            if f == "amount_words":
                lines, _ = line_images(v, split_lines(v, valley=True))
                cands = combine_lines(ex.htr.recognize_batch(lines))
                vals = [parse_amount_words(c.text).amount_paise for c in cands]
            else:
                cands = ex.htr.recognize_batch([v])[0]
                vals = [parse_amount_figures(c.text).amount_paise for c in cands]
            chosen = next((x for x in vals if x is not None), None)
            m = res.setdefault(f"{st}:{f}", {}).setdefault(name, {"n": 0, "exact": 0})
            m["n"] += 1
            m["exact"] += chosen == gt
    (REPO / "reports" / "detection" / "preprocess_variants.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    names = ["original", "grey", "clahe", "contrast", "otsu"]
    print(f"{'set:field':30}" + "".join(f"{n:>11}" for n in names))
    for k, v in res.items():
        print(f"{k:30}" + "".join(f"{v[n]['exact']:>6}/{v[n]['n']:<4}" for n in names))


if __name__ == "__main__":
    main()
