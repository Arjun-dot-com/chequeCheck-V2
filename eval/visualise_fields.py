"""Example visualisations (Phase 5): detected boxes + OCR result per field, one sheet per format.

    python -m eval.visualise_fields [--weights PATH] [--n 3]

Writes reports/detection/vis_<format>_<i>.jpg (git-ignored: IDRBT sheets show real cheques - keep them local).
Box colour: green = detector box, orange = template fallback. Label: field, reader state, normalised value.
Synthetic: held-out synthetic TEST leaves (GT boxes drawn thin grey for comparison). IDRBT: test split leaves.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "reports" / "detection"


def draw(img, res, gt_boxes=None):  # noqa: ANN001, ANN201
    vis = img.copy()
    s = max(1.0, img.shape[1] / 1600)
    for boxes in (gt_boxes or {}).values():
        for b in boxes:
            x1, y1, x2, y2 = (int(v) for v in b)
            cv2.rectangle(vis, (x1, y1), (x2, y2), (150, 150, 150), 1)
    for f, d in res.detections.items():
        x1, y1, x2, y2 = (int(v) for v in d["box_in_original"])
        col = (0, 170, 0) if d["source"] != "template_fallback" else (0, 140, 255)
        cv2.rectangle(vis, (x1, y1), (x2, y2), col, max(2, int(2 * s)))
        r = res.fields.get(f)
        val = "" if r is None else f" {r.state}: {str(r.value_normalised if r.value_normalised is not None else r.raw_text)[:40]}"
        txt = f"{f}{val}"
        fs = 0.5 * s
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
        yy = max(th + 4, y1 - 4)
        cv2.rectangle(vis, (x1, yy - th - 4), (x1 + tw + 4, yy + 2), (255, 255, 255), -1)
        cv2.putText(vis, txt, (x1 + 2, yy - 2), cv2.FONT_HERSHEY_SIMPLEX, fs, col, max(1, int(s)), cv2.LINE_AA)
    return vis


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights")
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    from cv_core.formats.identify import FormatIdentifier
    from cv_core.formats.profiles import profile_for
    from eval.idrbt_fields import idrbt_split, make_extractor

    ex = make_extractor(a.weights)
    ident = FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    syn = REPO / "data" / "synth" / "v1" / "test"
    jobs = []
    for line in list(open(syn / "gt.jsonl", encoding="utf-8"))[: a.n]:
        g = json.loads(line)
        jobs.append(("cts2010", syn / "images" / Path(g["image_path"]).name, g["boxes"]))
    test = idrbt_split()["test"]
    banks: dict = {}
    for r in test:  # one leaf per bank first, so every IDRBT layout is shown
        banks.setdefault(r["bank"], r)
    for r in list(banks.values())[: max(a.n, 4)]:
        jobs.append(("idrbt", REPO / "datasets" / "idrbt" / "images" / r["image_file"], None))
    for i, (fmt_name, p, gtb) in enumerate(jobs):
        img = cv2.imread(str(p))
        fmt = ident.identify(img)
        prof = profile_for(fmt.format)
        res = ex.extract(img, date_window=False, fallback_profile=prof) if prof is not None else ex.extract(img, date_window=False)
        out = OUT / f"vis_{fmt_name}_{i}.jpg"
        cv2.imwrite(str(out), draw(img, res, gtb), [cv2.IMWRITE_JPEG_QUALITY, 85])
        print(out.name, "format:", fmt.format, {f: r.state for f, r in res.fields.items()})


if __name__ == "__main__":
    main()
