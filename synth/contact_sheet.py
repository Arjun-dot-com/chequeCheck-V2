"""Contact sheet of synthetic samples with GT boxes drawn from the YOLO label files.

    python -m synth.contact_sheet --split-dir data/synth/v1/test --n 6 --out reports/synth_samples.png

Boxes are read back from labels/*.txt (not from gt.jsonl) so the sheet also
validates the YOLO export.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from .schema import YOLO_CLASSES

COLORS = [
    (230, 25, 75), (60, 180, 75), (0, 130, 200), (245, 130, 48), (145, 30, 180),
    (70, 240, 240), (240, 50, 230), (128, 128, 0), (0, 0, 128),
]


def draw_labels(img: np.ndarray, label_path: Path) -> np.ndarray:
    h, w = img.shape[:2]
    out = img.copy()
    if not label_path.is_file():
        return out
    for line in label_path.read_text(encoding="ascii").splitlines():
        c, cx, cy, bw, bh = line.split()
        ci = int(c)
        x1, y1 = int((float(cx) - float(bw) / 2) * w), int((float(cy) - float(bh) / 2) * h)
        x2, y2 = int((float(cx) + float(bw) / 2) * w), int((float(cy) + float(bh) / 2) * h)
        color = COLORS[ci % len(COLORS)][::-1]
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
        cv2.putText(out, YOLO_CLASSES[ci], (x1, max(12, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
    return out


def make_sheet(split_dirs: list[Path], n: int, out: Path, cols: int = 2, tile_w: int = 1000) -> Path:
    picks: list[tuple[Path, dict]] = []
    per_dir = -(-n // len(split_dirs))  # ceil: equal share from every split
    for d in split_dirs:
        with open(d / "gt.jsonl", encoding="utf-8") as fh:
            recs = [json.loads(l) for l in fh if l.strip()]
        step = max(1, len(recs) // per_dir)
        picks.extend((d, r) for r in recs[::step][:per_dir])
    picks = picks[:n]
    tiles = []
    for d, r in picks:
        img = cv2.imread(str(d / r["image_path"]))
        img = draw_labels(img, d / "labels" / (Path(r["image_path"]).stem + ".txt"))
        scale = tile_w / img.shape[1]
        img = cv2.resize(img, (tile_w, int(img.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        caption = f"{r['image_id']} | hand={r['fonts'].get('payee')} | micr={r['flags'].get('micr_font')} | " \
                  f"amt={r['fields']['amount_figures']['text']}"
        bar = np.full((28, tile_w, 3), 255, np.uint8)
        cv2.putText(bar, caption[:110], (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1, cv2.LINE_AA)
        tiles.append(np.vstack([bar, img]))
    tile_h = max(t.shape[0] for t in tiles)
    tiles = [np.vstack([t, np.full((tile_h - t.shape[0], tile_w, 3), 255, np.uint8)]) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.full((tile_h, tile_w, 3), 255, np.uint8))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    sheet = np.vstack(rows)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split-dir", action="append", required=True)
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--out", default="reports/synth_samples.png")
    args = ap.parse_args(argv)
    print(make_sheet([Path(p) for p in args.split_dir], args.n, Path(args.out)))


if __name__ == "__main__":
    main()
