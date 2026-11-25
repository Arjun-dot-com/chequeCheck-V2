"""Geometric preprocessing with an explicit, recorded transform.

V1 computed deskew on a binarised copy but ran detection on the *original*
image, so crops and geometry disagreed. Here preprocessing returns ONE BGR
image that is used for both detection and cropping, plus the 2x3 affine
``M`` mapping original-image pixels -> prepared-image pixels (and its
inverse), so every box can be traced back to the uploaded image.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

Box = tuple[float, float, float, float]


class PreparedImage(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    image: np.ndarray  # BGR, the geometry detection AND cropping use
    original_size: tuple[int, int]  # (w, h)
    matrix: list[list[float]]  # 2x3 affine original -> prepared
    steps: list[dict] = Field(default_factory=list)  # [{"step": ..., "params": {...}}]

    @property
    def inverse(self) -> np.ndarray:
        return cv2.invertAffineTransform(np.asarray(self.matrix, np.float64))


def identity_matrix() -> list[list[float]]:
    return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]


def apply_affine_to_box(box: Box, matrix: np.ndarray | list[list[float]]) -> Box:
    """Axis-aligned bounding box of an xyxy box after a 2x3 affine transform."""
    m = np.asarray(matrix, np.float64)
    x1, y1, x2, y2 = box
    pts = np.array([[x1, y1, 1], [x2, y1, 1], [x2, y2, 1], [x1, y2, 1]], np.float64)
    t = pts @ m.T
    return (float(t[:, 0].min()), float(t[:, 1].min()), float(t[:, 0].max()), float(t[:, 1].max()))


def pad_and_clip(box: Box, pad: int, width: int, height: int) -> tuple[int, int, int, int]:
    """Pad an xyxy box by ``pad`` px on every side and clip to the image; integer pixel box.

    x1/y1 are floored and x2/y2 ceiled before padding so the crop always contains the box.
    """
    x1, y1, x2, y2 = box
    ix1 = max(0, int(math.floor(x1)) - pad)
    iy1 = max(0, int(math.floor(y1)) - pad)
    ix2 = min(width, int(math.ceil(x2)) + pad)
    iy2 = min(height, int(math.ceil(y2)) + pad)
    return ix1, iy1, max(ix1, ix2), max(iy1, iy2)


def estimate_skew_deg(gray: np.ndarray, max_abs_deg: float = 10.0, min_lines: int = 3) -> float:
    """Skew from long near-horizontal line segments (printed rules, box edges). 0.0 if unsure.

    Positive result = content rotated clockwise in image coordinates (y down).
    """
    h, w = gray.shape[:2]
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=80, minLineLength=max(40, w // 6), maxLineGap=10)
    if lines is None:
        return 0.0
    angles: list[float] = []
    weights: list[float] = []
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):  # (N,1,4) in OpenCV 4, (N,4) in OpenCV 5
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
        if ang > 90:
            ang -= 180
        if ang < -90:
            ang += 180
        if abs(ang) <= max_abs_deg:
            angles.append(ang)
            weights.append(math.hypot(x2 - x1, y2 - y1))
    if len(angles) < min_lines:
        return 0.0
    order = np.argsort(angles)
    a = np.asarray(angles)[order]
    wts = np.asarray(weights)[order]
    cum = np.cumsum(wts)
    return float(a[np.searchsorted(cum, cum[-1] / 2)])  # length-weighted median


def rotation_matrix_expand(w: int, h: int, angle_deg: float) -> tuple[np.ndarray, int, int]:
    """Rotate about the centre by ``angle_deg`` (cv2 convention) on a canvas big enough to keep all pixels."""
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle_deg, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(math.ceil(h * sin + w * cos)), int(math.ceil(h * cos + w * sin))
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    return m, nw, nh


def prepare_image(image_bgr: np.ndarray, deskew: bool = True, max_side: int | None = None,
                  min_skew_deg: float = 0.3) -> PreparedImage:
    """Optional downscale + deskew applied to the BGR image itself; transform recorded."""
    if image_bgr is None or image_bgr.ndim != 3 or image_bgr.shape[2] != 3:
        raise ValueError("prepare_image expects a BGR image")
    h, w = image_bgr.shape[:2]
    m = np.array(identity_matrix(), np.float64)
    img = image_bgr
    steps: list[dict] = []
    if max_side and max(w, h) > max_side:
        s = max_side / max(w, h)
        img = cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        m = np.array([[s, 0, 0], [0, s, 0]], np.float64)
        steps.append({"step": "resize", "params": {"scale": round(s, 6), "max_side": max_side}})
    if deskew:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        skew = estimate_skew_deg(gray)
        if abs(skew) >= min_skew_deg:
            ih, iw = img.shape[:2]
            r, nw, nh = rotation_matrix_expand(iw, ih, skew)  # rotating by +skew levels a line at +skew
            img = cv2.warpAffine(img, r, (nw, nh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            m = np.vstack([r, [0, 0, 1]]) @ np.vstack([m, [0, 0, 1]])
            m = m[:2]
        steps.append({"step": "deskew", "params": {"estimated_deg": round(skew, 3), "applied": abs(skew) >= min_skew_deg,
                                                   "method": "hough_weighted_median", "min_skew_deg": min_skew_deg}})
    return PreparedImage(image=img, original_size=(w, h), matrix=m.tolist(), steps=steps)
