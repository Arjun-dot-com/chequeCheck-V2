"""IDRBT end-to-end field reading benchmark against the dataset's OWN labels (Phase 5).

    python -m eval.idrbt_fields --split test [--weights candidate.pt] [--tag existing]

Phase 5 tool on the v1 split. Phase 6 evaluation (split v2, all datasets): python -m eval.model_eval

IDRBT has no boxes, so detection itself is not scored. What IS scored, against DATA.xlsx-derived labels
(datasets/idrbt/annotations/labels.csv):
  * amount in words / figures, exact integer paise vs the derived final amount (only rows whose derived amount is
    "consistent"; flagged rows are excluded and counted);
  * both amounts correct; words == figures but wrong ("agree-but-wrong"); SILENT errors (confident but wrong);
  * payee: token recall vs the union of both writers' payee words (order is not labelled), and "all tokens found".
Detection presence per class (detector / template fallback / none) is reported as presence only, not accuracy.

Split (``idrbt_split``): Axis writer-disjoint (test = writers 6, 7); Canara / ICICI / Syndicate (one or two writers
each) alternate cheques per bank - writer overlap there is unavoidable and disclosed.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
LABELS = REPO / "datasets" / "idrbt" / "annotations" / "labels.csv"
IMAGES = REPO / "datasets" / "idrbt" / "images"
AXIS_TEST_WRITERS = {"6", "7"}


def idrbt_split() -> dict[str, list[dict]]:
    rows = list(csv.DictReader(open(LABELS, encoding="utf-8")))
    out: dict[str, list[dict]] = {"train": [], "test": []}
    by_bank: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: r["cheque_no"]):
        by_bank.setdefault(r["bank"], []).append(r)
    for bank, rs in by_bank.items():
        if bank == "AXIS BANK":
            for r in rs:
                out["test" if r["writer1_id"] in AXIS_TEST_WRITERS else "train"].append(r)
        else:
            for i, r in enumerate(rs):
                out["test" if i % 2 else "train"].append(r)
    return out


def _tokens(s: str | None) -> list[str]:
    return [t for t in re.split(r"[^A-Z]+", (s or "").upper()) if len(t) >= 2]


def make_extractor(weights: str | None):  # noqa: ANN201
    from cv_core.extraction import ChequeExtractor
    from cv_core.field_detector import FieldDetector

    if not weights:
        return ChequeExtractor(store_dir=None)
    from ultralytics import YOLO

    from cv_core.field_detector import UltralyticsBackend

    b = UltralyticsBackend.__new__(UltralyticsBackend)
    b.model, b.device, b.imgsz = YOLO(weights), None, 1024  # type: ignore[attr-defined]
    b.model_ref = {"model_id": "candidate", "path": weights}
    return ChequeExtractor(store_dir=None, detector=FieldDetector(b))


def run(split: str, weights: str | None) -> dict:
    from cv_core.formats.identify import FormatIdentifier
    from cv_core.formats.profiles import profile_for

    rows = idrbt_split()[split]
    ex = make_extractor(weights)
    ident = FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    items = []
    t0 = time.perf_counter()
    for i, r in enumerate(rows, 1):
        img = cv2.imread(str(IMAGES / r["image_file"]))
        fmt = ident.identify(img)
        prof = profile_for(fmt.format)
        res = ex.extract(img, date_window=False, fallback_profile=prof) if prof is not None else ex.extract(img, date_window=False)
        f = res.fields
        gt = int(r["derived_amount_paise"]) if r["derived_amount_paise"] else None
        gtoks = set(_tokens(r["w1_payee"])) | set(_tokens(r["w2_payee"]))
        ptoks = set(_tokens(f["payee"].raw_text))
        items.append({
            "image": r["image_file"], "bank": r["bank"], "format": fmt.format, "gt_paise": gt,
            "words": f["amount_words"].value_normalised, "words_state": f["amount_words"].state,
            "figures": f["amount_figures"].value_normalised, "figures_state": f["amount_figures"].state,
            "payee_raw": f["payee"].raw_text, "payee_token_recall": round(len(gtoks & ptoks) / max(1, len(gtoks)), 3),
            "payee_all_tokens": gtoks <= ptoks and bool(gtoks),
            "detected": {k: v["source"] for k, v in res.detections.items()},
        })
        print(f"{i}/{len(rows)} {r['image_file']} words={items[-1]['words']} figs={items[-1]['figures']} gt={gt}", flush=True)
    sec = (time.perf_counter() - t0) / max(1, len(rows))
    scored = [x for x in items if x["gt_paise"] is not None]

    def acc(key: str) -> dict:
        ok = sum(x[key] == x["gt_paise"] for x in scored)
        conf = [x for x in scored if x[f"{key}_state"] == "confident"]
        return {"exact": ok, "n": len(scored), "confident": len(conf), "silent_errors": sum(x[key] != x["gt_paise"] for x in conf)}

    classes = sorted({k for x in items for k in x["detected"]})
    summary = {
        "split": split, "weights": weights or "registry active", "n": len(items), "n_amount_scored": len(scored),
        "n_amount_flagged_excluded": len(items) - len(scored), "sec_per_cheque": round(sec, 2),
        "format": dict(Counter(x["format"] for x in items)),
        "amount_words": acc("words"), "amount_figures": acc("figures"),
        "both_correct": sum(x["words"] == x["figures"] == x["gt_paise"] for x in scored),
        "agree_but_wrong": sum(x["words"] is not None and x["words"] == x["figures"] != x["gt_paise"] for x in scored),
        "payee_mean_token_recall": round(sum(x["payee_token_recall"] for x in items) / max(1, len(items)), 3),
        "payee_all_tokens_found": sum(x["payee_all_tokens"] for x in items),
        "detection_presence": {c: dict(Counter(x["detected"].get(c, "none") for x in items)) for c in classes},
        "per_bank_amount_words_exact": {b: f"{sum(x['words'] == x['gt_paise'] for x in scored if x['bank'] == b)}/{sum(1 for x in scored if x['bank'] == b)}"
                                        for b in sorted({x['bank'] for x in scored})},
        "per_bank_amount_figures_exact": {b: f"{sum(x['figures'] == x['gt_paise'] for x in scored if x['bank'] == b)}/{sum(1 for x in scored if x['bank'] == b)}"
                                          for b in sorted({x['bank'] for x in scored})},
    }
    return {"summary": summary, "items": items}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["train", "test"], default="test")
    ap.add_argument("--weights")
    ap.add_argument("--tag", default="existing")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    res = run(a.split, a.weights)
    dest = REPO / "reports" / "detection"
    dest.mkdir(parents=True, exist_ok=True)
    # per-cheque items hold raw reads of REAL cheques (names): git-ignored location only; reports get the summary
    items = REPO / "datasets" / "_eval" / f"idrbt_{a.split}_{a.tag}_items.json"
    items.parent.mkdir(parents=True, exist_ok=True)
    items.write_text(json.dumps(res["items"], indent=1, default=str), encoding="utf-8")
    (dest / f"idrbt_{a.split}_{a.tag}.json").write_text(
        json.dumps({"summary": res["summary"], "items_path": items.relative_to(REPO).as_posix() + " (git-ignored)"}, indent=1, default=str),
        encoding="utf-8")
    print(json.dumps(res["summary"], indent=1))


if __name__ == "__main__":
    main()
