"""Scanner / phone-photo style augmentations with exact box transforms and recorded params."""

from __future__ import annotations

import math

import cv2
import numpy as np

BoxF = tuple[float, float, float, float]


def _rng_range(rng: np.random.Generator, r: list[float] | tuple[float, float]) -> float:
    return float(rng.uniform(r[0], r[1]))


def _background(h: int, w: int, photo: bool, rng: np.random.Generator) -> tuple[np.ndarray, dict]:
    if not photo:
        v = int(rng.integers(215, 246))
        bg = np.full((h, w, 3), v, np.float32) + rng.normal(0, 1.5, (h, w, 1)).astype(np.float32)
        return bg, {"type": "scanner_bed", "level": v}
    kind = str(rng.choice(["wood", "desk", "fabric", "dark"]))
    base = {
        "wood": (40, 90, 140), "desk": (150, 150, 145), "fabric": (110, 70, 60), "dark": (40, 40, 45),
    }[kind]
    base_arr = np.array(base, np.float32) + rng.normal(0, 18, 3).astype(np.float32)
    small = rng.normal(0, 1, (max(2, h // 64), max(2, w // 64), 1)).astype(np.float32)
    low = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)[..., None] * 14
    bg = base_arr[None, None, :] + low
    if kind == "wood":
        yy = np.arange(h, dtype=np.float32)[:, None, None]
        bg += 10 * np.sin(yy / rng.uniform(6, 14) + 3 * np.sin(np.arange(w, dtype=np.float32)[None, :, None] / 200))
    bg += rng.normal(0, 3, (h, w, 1)).astype(np.float32)
    return bg, {"type": "photo", "surface": kind, "base_bgr": [round(float(v), 1) for v in base_arr]}


def augment(
    img_bgr: np.ndarray, boxes: dict[str, BoxF], cfg: dict, rng: np.random.Generator
) -> tuple[np.ndarray, dict[str, BoxF], list[list[float]], dict]:
    """Return (augmented image, transformed boxes, cheque quad TL/TR/BR/BL, params)."""
    h, w = img_bgr.shape[:2]
    src = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    if not cfg.get("enabled", True):
        quad = src.tolist()
        return img_bgr, dict(boxes), quad, {"enabled": False}

    params: dict = {"enabled": True}
    photo = bool(rng.random() < cfg["p_photo_background"])
    # geometry around the cheque centre
    angle = _rng_range(rng, (-cfg["rotation_deg"], cfg["rotation_deg"])) if rng.random() < cfg["p_rotation"] else 0.0
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    centred = src - np.array([w / 2, h / 2], np.float32)
    rot = np.stack([centred[:, 0] * ca - centred[:, 1] * sa, centred[:, 0] * sa + centred[:, 1] * ca], axis=1)
    persp = 0.0
    if rng.random() < cfg["p_perspective"]:
        persp = float(cfg["perspective"])
        rot = rot + rng.uniform(-persp, persp, size=rot.shape).astype(np.float32) * w
    scale_rng = cfg["canvas_scale_photo"] if photo else cfg["canvas_scale_scan"]
    s = _rng_range(rng, scale_rng)
    mx = (s - 1.0) * w / 2
    my = mx * float(rng.uniform(0.7, 1.6)) if photo else mx
    mn = rot.min(axis=0)
    dst = (rot - mn + np.array([mx, my], np.float32)).astype(np.float32)
    cw = int(math.ceil(dst[:, 0].max() + mx))
    chh = int(math.ceil(dst[:, 1].max() + my))
    H = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(img_bgr, H, (cw, chh), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), H, (cw, chh), flags=cv2.INTER_LINEAR)
    bg, bg_params = _background(chh, cw, photo, rng)
    alpha = (mask.astype(np.float32) / 255.0)[..., None]
    out = warped.astype(np.float32) * alpha + bg * (1.0 - alpha)
    params.update(background=bg_params, rotation_deg=round(angle, 3), perspective_max_frac=persp,
                  canvas_scale=round(s, 4), homography=[[round(float(v), 6) for v in row] for row in H])

    # photometric
    if rng.random() < cfg["p_shadow"]:
        strength = _rng_range(rng, cfg["shadow_strength"])
        theta = float(rng.uniform(0, 2 * math.pi))
        yy, xx = np.mgrid[0:chh, 0:cw].astype(np.float32)
        proj = (xx * math.cos(theta) + yy * math.sin(theta))
        proj = (proj - proj.min()) / max(1e-6, float(proj.max() - proj.min()))
        out *= (1.0 - strength * proj)[..., None]
        params["shadow"] = {"strength": round(strength, 3), "theta": round(theta, 3)}
    if rng.random() < cfg["p_brightness_contrast"]:
        b = _rng_range(rng, cfg["brightness"])
        c = _rng_range(rng, cfg["contrast"])
        out = (out - 128.0) * c + 128.0 + b
        params["brightness_contrast"] = {"brightness": round(b, 2), "contrast": round(c, 3)}
    if rng.random() < cfg["p_noise"]:
        sigma = _rng_range(rng, cfg["noise_sigma"])
        out += rng.normal(0, sigma, out.shape).astype(np.float32)
        params["noise_sigma"] = round(sigma, 2)
    out = np.clip(out, 0, 255).astype(np.uint8)
    if rng.random() < cfg["p_blur"]:
        sigma = _rng_range(rng, cfg["blur_sigma"])
        out = cv2.GaussianBlur(out, (0, 0), sigma)
        params["blur_sigma"] = round(sigma, 3)
    if rng.random() < cfg["p_jpeg"]:
        params["jpeg_quality"] = int(rng.integers(int(cfg["jpeg_quality"][0]), int(cfg["jpeg_quality"][1]) + 1))

    new_boxes: dict[str, BoxF] = {}
    for name, (x1, y1, x2, y2) in boxes.items():
        pts = np.array([[[x1, y1]], [[x2, y1]], [[x2, y2]], [[x1, y2]]], np.float32)
        t = cv2.perspectiveTransform(pts, H)[:, 0, :]
        bx1, by1 = float(np.clip(t[:, 0].min(), 0, cw)), float(np.clip(t[:, 1].min(), 0, chh))
        bx2, by2 = float(np.clip(t[:, 0].max(), 0, cw)), float(np.clip(t[:, 1].max(), 0, chh))
        if bx2 - bx1 > 1 and by2 - by1 > 1:
            new_boxes[name] = (bx1, by1, bx2, by2)
    quad = cv2.perspectiveTransform(src[:, None, :], H)[:, 0, :].tolist()
    return out, new_boxes, quad, params
