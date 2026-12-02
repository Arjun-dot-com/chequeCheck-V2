"""Semi-automatic field boxes for IDRBT (Phase 5) - assistant-generated, visually checked, NOT human ground truth.

    python -m eval.idrbt_boxes --medians          # per-bank aligned median leaves (print only) + grid, for defining regions
    python -m eval.idrbt_boxes --build            # boxes for all 112 leaves -> datasets/idrbt/annotations/boxes.json
                                                  #   + YOLO labels + overlay sheets for visual checking

Method (generic, no labels used):
1. Within a bank every leaf carries the same print. Each scan is registered to its bank's reference leaf by a pure
   translation (phase correlation on a downsampled, edge-filtered image).
2. The per-pixel MEDIAN of the aligned leaves of a bank is the print alone (handwriting differs on every cheque and
   drops out of the median).
3. PRINTED classes (bank_block, ifsc, account_number, micr_line, date grid): ink extent of the MEDIAN inside a coarse
   region (config/idrbt_regions.yaml), mapped back to each scan by its translation.
4. HANDWRITTEN classes (payee, amount_words, amount_figures, signature): ink extent of |scan - median| inside a coarse
   zone - i.e. only what was written on that cheque.
Boxes are in each scan's own pixel coordinates. Every box carries its method so it is never mistaken for a human label.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

REPO = Path(__file__).resolve().parents[1]
IDR = REPO / "datasets" / "idrbt"
REGIONS = REPO / "config" / "idrbt_regions.yaml"
OUT = REPO / "reports" / "detection"
SCALE = 4  # registration on 1/4-size images


def _edges(gray: np.ndarray) -> np.ndarray:
    small = cv2.resize(gray, (gray.shape[1] // SCALE, gray.shape[0] // SCALE), interpolation=cv2.INTER_AREA).astype(np.float32)
    g = cv2.magnitude(cv2.Sobel(small, cv2.CV_32F, 1, 0), cv2.Sobel(small, cv2.CV_32F, 0, 1))
    return g - g.mean()


def translation(ref_e: np.ndarray, gray: np.ndarray) -> tuple[float, float, float]:
    """(dx, dy, response) to move ``gray`` onto the reference frame."""
    e = _edges(gray)
    h, w = min(ref_e.shape[0], e.shape[0]), min(ref_e.shape[1], e.shape[1])
    win = cv2.createHanningWindow((w, h), cv2.CV_32F)
    (dx, dy), resp = cv2.phaseCorrelate(ref_e[:h, :w], e[:h, :w], win)
    return -dx * SCALE, -dy * SCALE, float(resp)


def shift(img: np.ndarray, dx: float, dy: float, size: tuple[int, int]) -> np.ndarray:
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(img, m, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))


def banks() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in sorted(csv.DictReader(open(IDR / "annotations" / "labels.csv", encoding="utf-8")), key=lambda r: r["cheque_no"]):
        out.setdefault(r["bank"], []).append(r)
    return out


def aligned_stack(rows: list[dict]) -> tuple[list[np.ndarray], list[tuple[float, float, float]], tuple[int, int]]:
    ref = cv2.imread(str(IDR / "images" / rows[0]["image_file"]))
    size = (ref.shape[1], ref.shape[0])
    ref_e = _edges(cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY))
    imgs, shifts = [], []
    for r in rows:
        img = cv2.imread(str(IDR / "images" / r["image_file"]))
        dx, dy, resp = translation(ref_e, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        shifts.append((dx, dy, resp))
        imgs.append(shift(img, dx, dy, size))
    return imgs, shifts, size


def medians() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for bank, rows in banks().items():
        imgs, shifts, _ = aligned_stack(rows)
        med = np.median(np.stack(imgs), axis=0).astype(np.uint8)
        h, w = med.shape[:2]
        vis = med.copy()
        for i in range(1, 20):  # 5 % grid
            cv2.line(vis, (int(w * i / 20), 0), (int(w * i / 20), h), (0, 0, 255) if i % 2 == 0 else (200, 200, 255), 1)
            cv2.line(vis, (0, int(h * i / 20)), (w, int(h * i / 20)), (0, 0, 255) if i % 2 == 0 else (200, 200, 255), 1)
            if i % 2 == 0:
                cv2.putText(vis, f"{i * 5}", (int(w * i / 20) + 3, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)
                cv2.putText(vis, f"{i * 5}", (3, int(h * i / 20) - 4), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)
        name = bank.split()[0].lower()
        cv2.imwrite(str(OUT / f"idrbt_median_{name}.jpg"), cv2.resize(vis, (1400, int(1400 * h / w))), [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(f"{bank}: {len(rows)} leaves; |shift| max {max(abs(s[0]) + abs(s[1]) for s in shifts):.0f}px; "
              f"min phase-correlation response {min(s[2] for s in shifts):.3f}")


def _is_line_residue(w: int, h: int, max_thickness: int, min_length: int) -> bool:
    """Thin, long HORIZONTAL component = edge residue of a printed rule/frame after translation-only registration
    (found in Phase 6 on Axis amount_figures: 1-4 px tall, 57-537 px long). Vertical strokes are never dropped, since a
    handwritten '1' can be just as thin."""
    return h <= max_thickness and w >= min_length and w >= 10 * h


def _ink_box(mask: np.ndarray, x0: int, y0: int, min_area: int, line_residue: dict | None = None) -> list[float] | None:
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = [i for i in range(1, n) if st[i, 4] >= min_area]
    if line_residue:
        keep = [i for i in keep if not _is_line_residue(int(st[i, 2]), int(st[i, 3]), int(line_residue["max_thickness"]),
                                                        int(line_residue["min_length"]))]
    if not keep:
        return None
    xs1 = min(st[i, 0] for i in keep); ys1 = min(st[i, 1] for i in keep)  # noqa: E702
    xs2 = max(st[i, 0] + st[i, 2] for i in keep); ys2 = max(st[i, 1] + st[i, 3] for i in keep)  # noqa: E702
    return [float(x0 + xs1), float(y0 + ys1), float(x0 + xs2), float(y0 + ys2)]


def build() -> None:
    cfg = yaml.safe_load(REGIONS.read_text(encoding="utf-8"))
    printed, written = cfg["printed_classes"], cfg["written_classes"]
    all_boxes: dict[str, dict] = {}
    sheets = []
    for bank, rows in banks().items():
        key = bank.split()[0].lower()
        regs = cfg["banks"][key]
        imgs, shifts, size = aligned_stack(rows)
        med = np.median(np.stack(imgs), axis=0).astype(np.uint8)
        mg = cv2.cvtColor(med, cv2.COLOR_BGR2GRAY)
        w, h = size
        med_ink = cv2.adaptiveThreshold(mg, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 18)
        print_mask = cv2.dilate(med_ink, np.ones((int(cfg.get("print_mask_dilate", 5)),) * 2, np.uint8))
        written_b = list(written) + list((cfg.get("written_per_bank") or {}).get(key, []))
        printed_b = [c for c in printed if c not in written_b]
        for r, img, (dx, dy, resp) in zip(rows, imgs, shifts):
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            diff = cv2.subtract(mg, g)  # darker than the print-only median = handwriting
            hw = (diff > int(cfg["handwriting_diff_threshold"])).astype(np.uint8) * 255
            hw = cv2.morphologyEx(hw, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
            # registration is never pixel-exact: difference pixels ON the (dilated) print are edge residue, not writing
            hw = cv2.bitwise_and(hw, cv2.bitwise_not(print_mask))
            boxes = {}
            for cls, (u1, v1, u2, v2) in regs.items():
                x1, y1, x2, y2 = int(u1 * w), int(v1 * h), int(u2 * w), int(v2 * h)
                src = med_ink if cls in printed_b else hw if cls in written_b else None
                if src is None:
                    continue
                b = _ink_box(src[y1:y2, x1:x2], x1, y1, int(cfg["min_component_area"][("printed" if cls in printed_b else "written")]),
                             cfg.get("line_residue") if cls in written_b else None)
                if b is None:
                    continue
                pad = float(cfg["pad_px"])
                # back from the reference frame to THIS scan's pixels (undo the registration shift)
                boxes[cls] = [max(0.0, b[0] - dx - pad), max(0.0, b[1] - dy - pad), min(float(w), b[2] - dx + pad), min(float(h), b[3] - dy + pad)]
            all_boxes[r["image_file"]] = {"bank": bank, "boxes": boxes, "version": cfg["version"],
                                          "registration": {"dx": round(dx, 1), "dy": round(dy, 1), "response": round(resp, 3)},
                                          "method": "assistant-generated: per-bank aligned median (print) / scan-minus-median (handwriting), "
                                                    "ink extent inside coarse regions of config/idrbt_regions.yaml"}
            if len(sheets) < 400:
                vis = cv2.imread(str(IDR / "images" / r["image_file"]))
                for cls, (a1, b1, a2, b2) in boxes.items():
                    col = (0, 160, 0) if cls in written_b else (200, 80, 0)
                    cv2.rectangle(vis, (int(a1), int(b1)), (int(a2), int(b2)), col, 5)
                    cv2.putText(vis, cls, (int(a1) + 4, int(b1) + 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 3)
                missing = sorted(set(regs) - set(boxes))
                cv2.putText(vis, f"{r['image_file']} missing={missing}", (20, h - 20), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 255), 3)
                sheets.append(cv2.resize(vis, (560, int(560 * vis.shape[0] / vis.shape[1]))))
    dest = IDR / "annotations" / "boxes.json"
    if dest.is_file():  # keep every earlier version so older models stay reproducible
        old = json.loads(dest.read_text(encoding="utf-8"))
        old_v = next(iter(old.values()), {}).get("version", "idrbt-regions-1.0.0")
        if old_v != cfg["version"]:
            (IDR / "annotations" / f"boxes_{old_v}.json").write_text(json.dumps(old, indent=1), encoding="utf-8")
    dest.write_text(json.dumps(all_boxes, indent=1), encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    for k in range(0, len(sheets), 16):  # 4 x 4 contact sheets for visual checking
        grid = sheets[k:k + 16]
        hh = max(s.shape[0] for s in grid)
        grid = [np.vstack([s, np.full((hh - s.shape[0], s.shape[1], 3), 255, np.uint8)]) for s in grid]
        while len(grid) % 4:
            grid.append(np.full_like(grid[0], 255))
        cv2.imwrite(str(OUT / f"idrbt_boxes_sheet_{k // 16:02d}.jpg"), np.vstack([np.hstack(grid[i:i + 4]) for i in range(0, len(grid), 4)]),
                    [cv2.IMWRITE_JPEG_QUALITY, 80])
    miss = {c: sum(c not in v["boxes"] for v in all_boxes.values()) for c in printed + written}
    print(f"wrote {dest} ({len(all_boxes)} leaves); missing per class: {miss}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--medians", action="store_true")
    ap.add_argument("--build", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.medians:
        medians()
    if a.build:
        build()


if __name__ == "__main__":
    main()
