"""Phase 9: field detection - precision, recall, mAP50, mAP50-95 per field (ultralytics validator) on the CTS-2010
synthetic TEST split (generator boxes = exact ground truth; held-out handwriting fonts).

    python -m eval.p9_eval detection   -> reports/evaluation/detection.json

The ACTIVE detector is evaluated (the one the application uses). IDRBT and the printouts have no human-drawn boxes, so
their detection accuracy is NOT computed; detection presence / template-fallback rates from the end-to-end runs are
reported instead (eval/p9_report.py).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def run() -> dict:
    from ultralytics import YOLO

    from cv_core.field_detector import DETECTOR_TASK, FIELD_CLASSES
    from cv_core.model_registry import ModelRegistry

    reg = ModelRegistry(REPO / "models" / "registry.json")
    entry = reg.get_active(DETECTOR_TASK)
    test = REPO / "data" / "synth" / "v1" / "test"
    with tempfile.TemporaryDirectory() as td:
        y = Path(td) / "test.yaml"
        y.write_text(f"path: {test.as_posix()}\ntrain: images\nval: images\nnames:\n" + "".join(f"  {i}: {c}\n" for i, c in enumerate(FIELD_CLASSES)),
                     encoding="utf-8")
        m = YOLO(str(reg.verified_path(entry))).val(data=str(y), split="val", imgsz=int(entry.params.get("imgsz", 1024)), batch=8,
                                                    conf=0.001, iou=0.6, plots=False, verbose=False, project=td, name="val")
    b = m.box
    per = {}
    for i, c in enumerate(FIELD_CLASSES):
        idx = list(b.ap_class_index).index(i) if i in list(b.ap_class_index) else None
        if idx is None:
            per[c] = None
            continue
        per[c] = {"precision": round(float(b.p[idx]), 4), "recall": round(float(b.r[idx]), 4),
                  "mAP50": round(float(b.ap50[idx]), 4), "mAP50_95": round(float(b.maps[i]), 4)}
    res = {"detector": entry.id, "data": "CTS-2010 synthetic test split (500 leaves, generator boxes)",
           "overall": {"precision": round(float(b.mp), 4), "recall": round(float(b.mr), 4), "mAP50": round(float(b.map50), 4),
                       "mAP50_95": round(float(b.map), 4)},
           "per_field": per,
           "note": "precision/recall at the validator's operating point (ultralytics, conf 0.001 sweep); mAP over IoU 0.5 / 0.5:0.95"}
    out = REPO / "reports" / "evaluation" / "detection.json"
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))
    return res
