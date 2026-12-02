"""Existing field detector on each format (Phase 3 evidence for "one detector vs per-format detectors").

    python -m eval.detector_coverage [--synth-n 112]

For every image: which of the 9 classes the YOLO detector finds (vs template fallback), its score, and where the box
lies relative to the CTS-2010 template region (centre inside the region = consistent with the CTS layout).
No training, no labels needed (IDRBT has no boxes). Output: reports/formats/detector_coverage.json + printed table.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
SETS = {
    "idrbt": lambda n: sorted((REPO / "datasets" / "idrbt" / "images").glob("*.tif"))[:n],
    "cts2010_synthetic": lambda n: sorted((REPO / "data" / "synth" / "v1" / "test" / "images").glob("*.jpg"))[:n],
    "printout_photos": lambda n: sorted((REPO / "data" / "printout" / "photos").glob("*.jpg"))[:n],
}


def run(n_per_set: int) -> dict:
    from cv_core.field_detector import FieldDetector
    from cv_core.geometry import prepare_image

    det = FieldDetector.from_registry(REPO / "models" / "registry.json")
    regions = det.profile.regions
    out: dict = {"detector": getattr(det.backend, "model_ref", None), "sets": {}}
    for name, lister in SETS.items():
        files = lister(n_per_set)
        if not files:
            out["sets"][name] = {"n": 0, "note": "no images found"}
            continue
        per_class: dict[str, dict[str, list]] = {c: {"found": [], "score": [], "in_template": []} for c in regions}
        t0 = time.perf_counter()
        for p in files:
            img = cv2.imread(str(p))
            prepared = prepare_image(img, deskew=True)
            dets = det.detect(prepared)
            h, w = prepared.image.shape[:2]
            for c in regions:
                d = dets.get(c)
                found = d is not None and d.source == "detector"
                per_class[c]["found"].append(found)
                if found:
                    per_class[c]["score"].append(float(d.confidence or 0))
                    x1, y1, x2, y2 = d.box
                    u1, v1, u2, v2 = regions[c]
                    cx, cy = (x1 + x2) / 2 / w, (y1 + y2) / 2 / h
                    per_class[c]["in_template"].append(u1 <= cx <= u2 and v1 <= cy <= v2)
        out["sets"][name] = {
            "n": len(files), "sec_per_image": round((time.perf_counter() - t0) / len(files), 3),
            "classes": {c: {"detected": round(sum(v["found"]) / len(v["found"]), 3),
                            "median_score": round(statistics.median(v["score"]), 3) if v["score"] else None,
                            "centre_in_cts_region": round(sum(v["in_template"]) / len(v["in_template"]), 3) if v["in_template"] else None}
                        for c, v in per_class.items()},
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=112, help="images per set (IDRBT has 112)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    res = run(a.n)
    dest = REPO / "reports" / "formats"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "detector_coverage.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    sets = [s for s in res["sets"] if res["sets"][s].get("n")]
    print("class            " + "".join(f"{s[:22]:>34}" for s in sets))
    print("                 " + "".join(f"{'detected / score / in-CTS':>34}" for _ in sets))
    for c in next(iter(res["sets"][s]["classes"] for s in sets)):
        row = ""
        for s in sets:
            m = res["sets"][s]["classes"][c]
            inside = m["centre_in_cts_region"]
            score = m["median_score"]
            row += f"{m['detected']:>14.0%}{(score if score is not None else '-'):>10}{(f'{inside:.0%}' if inside is not None else '-'):>10}"
        print(f"{c:17}{row}")
    print("n: " + ", ".join(f"{s}={res['sets'][s]['n']} ({res['sets'][s]['sec_per_image']}s/img)" for s in sets))


if __name__ == "__main__":
    main()
