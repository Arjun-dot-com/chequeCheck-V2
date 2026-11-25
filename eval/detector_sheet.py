"""Visual contact sheet of FieldDetector output on an UNLABELLED image set (printout / public).

    python -m eval.detector_sheet --images data/printout/photos --out reports/detector/<run_id>/printout_sheet.png

Solid coloured boxes = detector (with score); grey boxes tagged TPL = template fallback
(lower trust). Missing classes are listed in the caption. For manual inspection only —
there is no ground truth here, so no metric is computed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from cv_core.field_detector import FIELD_CLASSES, FieldDetector
from cv_core.geometry import prepare_image

COLORS = [(230, 25, 75), (60, 180, 75), (0, 130, 200), (245, 130, 48), (145, 30, 180),
          (70, 240, 240), (240, 50, 230), (128, 128, 0), (0, 0, 128)]
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


def draw(image: np.ndarray, dets: dict) -> np.ndarray:  # noqa: ANN001
    out = image.copy()
    th = max(2, out.shape[1] // 700)
    fs = max(0.5, out.shape[1] / 2200)
    for name, d in dets.items():
        x1, y1, x2, y2 = (int(v) for v in d.box)
        if d.source == "detector":
            color = COLORS[FIELD_CLASSES.index(name)][::-1]
            label = f"{name} {d.confidence:.2f}"
        else:
            color = (150, 150, 150)
            label = f"TPL {name}"
        cv2.rectangle(out, (x1, y1), (x2, y2), color, th)
        cv2.putText(out, label, (x1, max(14, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, fs, color, max(1, th - 1), cv2.LINE_AA)
    return out


def make_sheet(detector: FieldDetector, images: list[Path], out: Path, tile_w: int = 900, cols: int = 2) -> dict:
    tiles: list[np.ndarray] = []
    summary: dict[str, dict] = {}
    for p in images:
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        prepared = prepare_image(img)
        dets = detector.detect(prepared)
        vis = draw(prepared.image, dets)
        n_det = sum(d.source == "detector" for d in dets.values())
        n_tpl = sum(d.source == "template_fallback" for d in dets.values())
        missing = [c for c in FIELD_CLASSES if c not in dets]
        summary[p.name] = {"detector": n_det, "template_fallback": n_tpl, "missing": missing,
                           "deskew": next((s["params"] for s in prepared.steps if s["step"] == "deskew"), None)}
        scale = tile_w / vis.shape[1]
        vis = cv2.resize(vis, (tile_w, int(vis.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        bar = np.full((26, tile_w, 3), 255, np.uint8)
        cap = f"{p.name} | det {n_det} | tpl {n_tpl} | missing {len(missing)}"
        cv2.putText(bar, cap[:100], (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        tiles.append(np.vstack([bar, vis]))
    if not tiles:
        raise SystemExit("no readable images")
    th = max(t.shape[0] for t in tiles)
    tiles = [np.vstack([t, np.full((th - t.shape[0], tile_w, 3), 255, np.uint8)]) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.full((th, tile_w, 3), 255, np.uint8))
    sheet = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    out.with_suffix(".json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", required=True, help="directory of images")
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--registry", default="models/registry.json")
    ap.add_argument("--device", default=None)
    args = ap.parse_args(argv)
    imgs = sorted(p for p in Path(args.images).iterdir() if p.suffix.lower() in IMG_EXT)
    step = max(1, len(imgs) // args.n)
    picks = imgs[::step][: args.n]
    det = FieldDetector.from_registry(args.registry, device=args.device)
    s = make_sheet(det, picks, Path(args.out))
    print(json.dumps(s, indent=1))


if __name__ == "__main__":
    main()
