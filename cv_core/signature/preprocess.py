"""Signature image normalisation shared by training and inference (105x105, ink = 1.0)."""

from __future__ import annotations

import cv2
import numpy as np

SIZE = 105


def normalise_signature(img: np.ndarray, size: int = SIZE) -> np.ndarray:
    """Grayscale -> Otsu ink mask -> crop to ink bbox -> pad to square -> resize -> float32 in [0,1], ink high.

    Inverting (ink = 1, paper = 0) makes the zero background stable across paper colours/pantographs.
    """
    if img is None or img.size == 0:
        raise ValueError("empty signature image")
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ys, xs = np.where(mask > 0)
    if len(xs) < 10:
        crop = 255 - gray
    else:
        x1, x2, y1, y2 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        crop = 255 - gray[y1:y2, x1:x2]
        crop = np.where(mask[y1:y2, x1:x2] > 0, crop, 0).astype(np.uint8)  # drop background texture
    h, w = crop.shape
    side = max(h, w) + 8
    canvas = np.zeros((side, side), np.uint8)
    canvas[(side - h) // 2:(side - h) // 2 + h, (side - w) // 2:(side - w) // 2 + w] = crop
    out = cv2.resize(canvas, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    return out


def load_normalised(path: str) -> np.ndarray:
    data = np.fromfile(path, np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"cannot read {path}")
    return normalise_signature(img)
