"""Field-detector benchmark against GROUND-TRUTH boxes (Phase 5).

    python -m eval.detector_benchmark [--n 200] [--weights path/to/best.pt] [--tag name]

Ground truth exists only for the synthetic CTS-2010 split (rendered ink extents). IDRBT has no boxes, so no detection
accuracy is claimed for it here (see eval/idrbt_fields.py for its label-based end-to-end reading benchmark).

Per class: recall@IoU0.5 (GT box matched by the detector's box of that class), precision@0.5 (detected box overlaps its
GT box), median IoU, and how often the field fell back to the template. Boxes are compared in ORIGINAL image
coordinates after the pipeline's own preprocessing (deskew), so coordinate-mapping errors would show up as low IoU.

Position stress test (``--stress``): each leaf is shrunk to 70 % and pasted at a random offset on a larger canvas of its
own background colour; GT boxes are transformed the same way. A detector that relied on absolute CTS-2010 positions
would lose recall here.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]
GT = REPO / "data" / "synth" / "v1" / "test" / "gt.jsonl"


def iou(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def stress(img: np.ndarray, boxes: dict, rng: np.random.Generator) -> tuple[np.ndarray, dict]:
    h, w = img.shape[:2]
    s = 0.7
    small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    bg = np.median(img[:10].reshape(-1, 3), axis=0).astype(np.uint8)
    canvas = np.empty_like(img)
    canvas[:] = bg
    ox, oy = int(rng.integers(0, w - small.shape[1])), int(rng.integers(0, h - small.shape[0]))
    canvas[oy:oy + small.shape[0], ox:ox + small.shape[1]] = small
    tb = {c: [[x1 * s + ox, y1 * s + oy, x2 * s + ox, y2 * s + oy] for x1, y1, x2, y2 in bs] for c, bs in boxes.items()}
    return canvas, tb


def run(n: int, weights: str | None, do_stress: bool) -> dict:
    from cv_core.field_detector import FIELD_CLASSES, FieldDetector, UltralyticsBackend
    from cv_core.geometry import prepare_image
    from cv_core.model_registry import ModelRegistry

    reg = ModelRegistry(REPO / "models" / "registry.json")
    if weights:
        entry = reg.get_active("field_detector").model_copy(update={"file_path": weights, "sha256": __import__("cv_core.model_registry", fromlist=["sha256_file"]).sha256_file(weights)})
        reg_path_fix = Path(weights)
        backend = UltralyticsBackend.__new__(UltralyticsBackend)
        from ultralytics import YOLO

        backend.model, backend.device, backend.imgsz = YOLO(str(reg_path_fix)), None, int(entry.params.get("imgsz", 1024))  # type: ignore[attr-defined]
        backend.model_ref = {"model_id": "candidate", "path": str(weights)}
        det = FieldDetector(backend, template_fallback=True)
    else:
        det = FieldDetector.from_registry(reg)
    rng = np.random.default_rng(20261202)
    rows = [json.loads(line) for line in open(GT, encoding="utf-8")][:n]
    out = {}
    for variant in (["original", "stress"] if do_stress else ["original"]):
        per = {c: {"tp": 0, "gt": 0, "det": 0, "iou": [], "fallback": 0} for c in FIELD_CLASSES}
        for g in rows:
            img = cv2.imread(str(REPO / "data" / "synth" / "v1" / "test" / "images" / Path(g["image_path"]).name))
            boxes = g["boxes"]
            if variant == "stress":
                img, boxes = stress(img, boxes, rng)
            prepared = prepare_image(img, deskew=True)
            dets = det.detect(prepared)
            for c in FIELD_CLASSES:
                gtb = boxes.get(c)
                d = dets.get(c)
                if gtb:
                    per[c]["gt"] += 1
                if d is None:
                    continue
                if d.source == "template_fallback":
                    per[c]["fallback"] += 1
                    continue
                per[c]["det"] += 1
                if gtb:
                    best = max(iou(list(d.box_in_original), b) for b in gtb)
                    per[c]["iou"].append(best)
                    per[c]["tp"] += best >= 0.5
        out[variant] = {c: {"recall@0.5": round(v["tp"] / max(1, v["gt"]), 3), "precision@0.5": round(v["tp"] / max(1, v["det"]), 3),
                            "median_iou": round(statistics.median(v["iou"]), 3) if v["iou"] else None,
                            "template_fallback": v["fallback"], "n_gt": v["gt"]} for c, v in per.items()}
    return {"n": len(rows), "weights": weights or "registry active", "results": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--weights")
    ap.add_argument("--tag", default="existing")
    ap.add_argument("--stress", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    res = run(a.n, a.weights, a.stress)
    dest = REPO / "reports" / "detection"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / f"benchmark_{a.tag}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    for variant, per in res["results"].items():
        print(f"\n[{a.tag}] synthetic test n={res['n']} variant={variant}")
        print(f"{'class':16}{'recall@.5':>10}{'prec@.5':>9}{'medIoU':>8}{'fallback':>9}")
        for c, m in per.items():
            print(f"{c:16}{m['recall@0.5']:>10.3f}{m['precision@0.5']:>9.3f}{(m['median_iou'] or 0):>8.3f}{m['template_fallback']:>9}")


if __name__ == "__main__":
    main()
