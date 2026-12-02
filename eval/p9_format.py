"""Phase 9: format identification - accuracy, confusion matrix and unknown-format handling, per dataset.

    python -m eval.p9_eval format     -> reports/evaluation/format.json

Positives: TEST splits only - CTS-2010 synthetic test (all 500), printouts test (writer 2), IDRBT v2 test (the format
index's own reference leaves are excluded). Negatives are CONSTRUCTED images that are not a supported layout: a printed
text page, a blank page, noise, and supported leaves turned upside down. They measure unknown-format handling only;
they are not a sample of real-world unsupported cheques.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]
FAM = {"cts2010_synthetic": "cts2010", "idrbt": "idrbt", "unknown": "unknown"}


def _negatives(samples: dict[str, list]) -> list[tuple[str, np.ndarray]]:
    rng = np.random.default_rng(9)
    page = np.full((1100, 2400, 3), 250, np.uint8)
    for i in range(28):
        cv2.putText(page, f"Clause {i + 1}. The parties agree that the terms set out herein shall apply {i}.", (60, 60 + i * 37),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (40, 40, 40), 2)
    out = [("text_page", page), ("blank_page", np.full((900, 2000, 3), 255, np.uint8)),
           ("noise", rng.integers(0, 255, (800, 1700, 3), dtype=np.uint8))]
    for ds in ("cts2010_synthetic", "idrbt"):
        for s in samples[ds][:5]:
            img = cv2.imread(str(REPO / s.image_path))
            out.append((f"upside_down:{s.sample_id}", cv2.rotate(img, cv2.ROTATE_180)))
    return out


def run() -> dict:
    from dataio import load
    from cv_core.formats.identify import FormatIdentifier
    from eval.model_eval import format_references

    ident = FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    refs = format_references()
    samples = {ds: load(ds, "test") for ds in ("cts2010_synthetic", "cts2010_printout", "idrbt")}
    res: dict = {"index_version": getattr(ident, "version", None), "datasets": {}, "negatives": {}}
    confusion: dict[str, Counter] = {}
    for ds, ss in samples.items():
        rows = []
        for s in ss:
            if s.image_path in refs:
                continue
            r = ident.identify(cv2.imread(str(REPO / s.image_path)))
            rows.append((s.cheque_format, FAM.get(r.format, r.format), r.status, r.similarity, r.margin, s.layout, r.layout))
        n = len(rows)
        correct = sum(p == t for t, p, *_ in rows)
        conf = confusion.setdefault(ss[0].cheque_format, Counter())
        conf.update(p for _, p, *_ in rows)
        layout_ok = None
        if ds == "idrbt":
            layout_ok = sum(1 for t, p, st, _, _, true_l, pred_l in rows if p == "idrbt" and pred_l == true_l)
        res["datasets"][ds] = {"n": n, "correct": correct, "accuracy": round(correct / n, 4) if n else None,
                               "unknown": sum(p == "unknown" for _, p, *_ in rows),
                               "wrong_known_format": sum(p not in (t, "unknown") for t, p, *_ in rows),
                               "excluded_reference_leaves": len(ss) - n,
                               "idrbt_bank_layout_correct": layout_ok,
                               "similarity_min_correct": round(min((sim for t, p, _, sim, *_ in rows if p == t and sim is not None), default=0), 3)}
    neg = []
    for name, img in _negatives(samples):
        r = ident.identify(img)
        neg.append({"case": name, "format": r.format, "status": r.status, "similarity": r.similarity})
        confusion.setdefault("not_a_supported_layout", Counter())[FAM.get(r.format, r.format)] += 1
    res["negatives"] = {"n": len(neg), "reported_unknown": sum(x["format"] == "unknown" for x in neg),
                        "assigned_a_format": [x for x in neg if x["format"] != "unknown"], "cases": neg}
    res["confusion"] = {t: dict(c) for t, c in confusion.items()}
    out = REPO / "reports" / "evaluation" / "format.json"
    out.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "negatives"}, indent=1, default=str))
    print("negatives unknown:", res["negatives"]["reported_unknown"], "/", res["negatives"]["n"])
    return res
