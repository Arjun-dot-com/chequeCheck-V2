"""Pen-ink isolation for handwritten fields on printed cheque forms.

Cheque print (labels such as "Rupees"/"Pay", ruled lines, box borders, the printed currency glyph) is black or
dark grey; handwriting is very often in coloured (blue/green/violet) pen. When the ink in a crop is clearly
chromatic, every achromatic ink pixel is whitened so the recogniser sees only the writing.

Safety: if the ink is NOT clearly chromatic (black pen, greyscale scan) the crop is returned unchanged and
the step records why - black-pen cheques simply keep the previous behaviour. No label or expected value is
used; the decision depends only on the crop's own colours.
"""

from __future__ import annotations

import cv2
import numpy as np

SAT_MIN = 60          # HSV saturation (0-255) above which an ink pixel counts as coloured pen
MIN_CHROMA_SHARE = 0.35  # share of ink pixels that must be coloured to trust the colour split


def remove_rules_and_tighten(crop: np.ndarray, pad: int = 6) -> np.ndarray:
    """Whiten long printed rules (horizontal >= 1/4 width, vertical >= 80% height) and crop to the ink box.
    Generic form clean-up for handwriting lines; uses nothing but the crop."""
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    if h < 8 or w < 8:
        return crop
    th = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 12)
    hor = cv2.morphologyEx(th, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 4), 1)))
    ver = cv2.morphologyEx(th, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(10, int(h * 0.8)))))
    rules = cv2.dilate(cv2.bitwise_or(hor, ver), np.ones((3, 3), np.uint8))
    out = crop.copy()
    out[rules > 0] = 255
    ink = cv2.morphologyEx(cv2.bitwise_and(th, cv2.bitwise_not(rules)), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    ys, xs = np.nonzero(ink)
    if len(xs) < 20:
        return out
    x0, x1 = max(0, int(np.percentile(xs, 0.5)) - pad), min(w, int(np.percentile(xs, 99.5)) + pad + 1)
    y0, y1 = max(0, int(np.percentile(ys, 0.5)) - pad), min(h, int(np.percentile(ys, 99.5)) + pad + 1)
    return out[y0:y1, x0:x1] if x1 - x0 > 10 and y1 - y0 > 6 else out


def pen_only(crop: np.ndarray) -> tuple[np.ndarray, dict]:
    if crop.ndim != 3 or crop.size == 0:
        return crop, {"step": "pen_only", "applied": False, "reason": "not a colour crop"}
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h = crop.shape[0]
    dark = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, max(15, (h // 3) | 1), 10) > 0
    coloured = (hsv[:, :, 1] > SAT_MIN) & (hsv[:, :, 2] < 235)
    ink = dark | coloured
    n_ink = int(ink.sum())
    if n_ink < 50:
        return crop, {"step": "pen_only", "applied": False, "reason": "almost no ink"}
    share = float((coloured & ink).sum()) / n_ink
    if share < MIN_CHROMA_SHARE:
        return crop, {"step": "pen_only", "applied": False, "chromatic_share": round(share, 3),
                      "reason": "ink is not clearly coloured (black pen or greyscale): crop unchanged"}
    keep = cv2.dilate(coloured.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0  # keep anti-aliased stroke edges
    out = np.where(keep[..., None], crop, np.uint8(255))
    return out, {"step": "pen_only", "applied": True, "chromatic_share": round(share, 3),
                 "rule": f"keep pixels with HSV saturation > {SAT_MIN} (dilated 3x3); whiten the rest"}
