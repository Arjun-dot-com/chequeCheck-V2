"""Image-quality metrics for IQ-01 (measured on the image resized to 1600 px wide)."""

from __future__ import annotations

import cv2
import numpy as np

from cv_core.geometry import estimate_skew_deg
from validation.rules_base import QualityMetrics

REF_WIDTH = 1600


def measure(image_bgr: np.ndarray) -> QualityMetrics:
    h, w = image_bgr.shape[:2]
    s = REF_WIDTH / w
    img = cv2.resize(image_bgr, (REF_WIDTH, max(1, round(h * s))), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    lap = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    # glare = near-saturated pixels clearly brighter than their local background (a white scan is not glare)
    small = cv2.resize(gray, (400, max(1, round(gray.shape[0] * 400 / REF_WIDTH))), interpolation=cv2.INTER_AREA)
    bg = cv2.resize(cv2.medianBlur(small, 31), (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    glare = float(((gray >= 250) & (gray.astype(np.int16) - bg.astype(np.int16) > 25)).mean())
    return QualityMetrics(width_px=w, height_px=h, laplacian_var=round(lap, 2), glare_frac=round(glare, 4),
                          skew_deg=round(estimate_skew_deg(gray, max_abs_deg=45.0), 2))
