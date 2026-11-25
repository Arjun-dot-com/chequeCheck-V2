"""Handwriting-style text and signature rendering with per-character jitter."""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw
from pydantic import BaseModel

from .fonts import load_font

Box = tuple[int, int, int, int]


class HandParams(BaseModel):
    """Per-field writer parameters (sampled once per field, jittered per char)."""

    font_path: str
    size_px: float
    color_rgb: tuple[int, int, int]
    slant_deg: float = 0.0
    slant_char_jitter_deg: float = 2.0
    size_jitter: float = 0.06
    wobble_px: float = 2.0
    wobble_period_px: float = 180.0
    wobble_phase: float = 0.0
    drift_slope: float = 0.0  # baseline slope (px per px)
    stroke_width: int = 0
    tracking: float = 0.0  # extra advance as fraction of size


def union_box(a: Box | None, b: Box | None) -> Box | None:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def text_advance(text: str, p: HandParams, scale: float = 1.0) -> float:
    font = load_font(p.font_path, round(p.size_px * scale))
    return float(font.getlength(text)) * (1.0 + p.tracking)


def _paste_mask(img: Image.Image, mask: Image.Image, x: int, y: int, color: tuple[int, int, int]) -> Box | None:
    """Composite ``color`` onto ``img`` through ``mask`` at (x, y); return ink box in img coords."""
    bb = mask.getbbox()
    if bb is None:
        return None
    W, H = img.size
    x1, y1, x2, y2 = x + bb[0], y + bb[1], x + bb[2], y + bb[3]
    if x2 <= 0 or y2 <= 0 or x1 >= W or y1 >= H:
        return None
    img.paste(color, (x, y), mask)
    return (max(0, x1), max(0, y1), min(W, x2), min(H, y2))


def draw_hand_text(
    img: Image.Image,
    text: str,
    x: float,
    baseline_y: float,
    p: HandParams,
    rng: np.random.Generator,
    max_width: float | None = None,
) -> Box | None:
    """Render ``text`` character by character starting at (x, baseline). Returns the ink box."""
    scale = 1.0
    if max_width is not None:
        width = text_advance(text, p)
        if width > max_width:
            scale = max(0.45, max_width / width)
    box: Box | None = None
    cx = float(x)
    x0 = float(x)
    for ch in text:
        size = p.size_px * scale * (1.0 + rng.normal(0.0, p.size_jitter))
        font = load_font(p.font_path, round(size))
        adv = float(font.getlength(ch))
        if ch.isspace():
            cx += adv * (1.0 + rng.uniform(-0.15, 0.35)) + p.tracking * size
            continue
        ascent, descent = font.getmetrics()
        slant = math.tan(math.radians(p.slant_deg + rng.normal(0.0, p.slant_char_jitter_deg)))
        pad = int(abs(slant) * ascent) + p.stroke_width + 4
        cw = int(adv + 2 * pad + size * 0.6)
        chh = ascent + descent + 2 * pad
        mask = Image.new("L", (cw, chh), 0)
        base_in = pad + ascent
        ImageDraw.Draw(mask).text(
            (pad, base_in), ch, font=font, fill=255, anchor="ls",
            stroke_width=p.stroke_width, stroke_fill=255,
        )
        if abs(slant) > 1e-3:
            mask = mask.transform(
                mask.size, Image.Transform.AFFINE, (1, slant, -slant * base_in, 0, 1, 0),
                resample=Image.Resampling.BILINEAR,
            )
        intensity = float(np.clip(rng.normal(0.93, 0.05), 0.7, 1.0))
        if intensity < 0.999:
            mask = mask.point(lambda v, k=intensity: int(v * k))
        wobble = p.wobble_px * math.sin(2 * math.pi * (cx - x0) / p.wobble_period_px + p.wobble_phase)
        wobble += rng.normal(0.0, p.wobble_px * 0.25) + p.drift_slope * (cx - x0)
        px = int(round(cx - pad))
        py = int(round(baseline_y + wobble - base_in))
        box = union_box(box, _paste_mask(img, mask, px, py, p.color_rgb))
        cx += adv * (1.0 + rng.normal(0.0, 0.03)) + p.tracking * size
    return box


def fit_lines(words: list[str], widths: list[float], p: HandParams, force_break: bool) -> tuple[list[str], float]:
    """Greedy-wrap ``words`` into at most len(widths) lines; returns (lines, scale)."""
    for scale in (1.0, 0.92, 0.84, 0.76, 0.68, 0.6, 0.52):
        lines: list[str] = []
        cur: list[str] = []
        li = 0
        ok = True
        for w in words:
            trial = " ".join(cur + [w])
            if text_advance(trial, p, scale) <= widths[min(li, len(widths) - 1)] or not cur:
                cur.append(w)
            else:
                lines.append(" ".join(cur))
                cur = [w]
                li += 1
                if li >= len(widths):
                    ok = False
                    break
        if ok:
            lines.append(" ".join(cur))
            if all(text_advance(l, p, scale) <= widths[i] for i, l in enumerate(lines)):
                if force_break and len(lines) == 1 and len(words) >= 3 and len(widths) > 1:
                    cut = max(1, int(len(words) * 0.6))
                    lines = [" ".join(words[:cut]), " ".join(words[cut:])]
                return lines, scale
    # last resort: two halves, renderer squeezes them
    cut = max(1, len(words) // 2)
    return [" ".join(words[:cut]), " ".join(words[cut:])], 0.5


# --------------------------------------------------------------------------- signatures


class SignatureStyle(BaseModel):
    """Stable per-signatory style; each rendered sample jitters around it."""

    signatory_id: str
    display_text: str  # what is written (name / surname / initials)
    font_path: str
    font_family: str
    mode: str  # name_scribble | scribble | name
    slant_deg: float
    size_frac: float  # text height as fraction of box height
    strokes: list[list[tuple[float, float]]]  # cubic bezier control points, normalised 0..1
    underline: bool
    stroke_px: float


def sample_signature_style(
    rng: np.random.Generator, signatory_id: str, name: str, font_family: str, font_path: str
) -> SignatureStyle:
    parts = name.replace(".", "").split()
    r = rng.random()
    if r < 0.35:
        display = parts[-1]
    elif r < 0.6:
        display = "".join(p[0] for p in parts[:-1]) + " " + parts[-1]
    elif r < 0.8:
        display = parts[0] + " " + parts[-1][0]
    else:
        display = name
    mode = str(rng.choice(["name_scribble", "scribble", "name"], p=[0.55, 0.2, 0.25]))
    strokes: list[list[tuple[float, float]]] = []
    for _ in range(int(rng.integers(1, 4))):
        x0 = float(rng.uniform(0.0, 0.5))
        x3 = float(rng.uniform(x0 + 0.3, 1.0))
        pts = [
            (x0, float(rng.uniform(0.3, 0.9))),
            (float(rng.uniform(x0, x3)), float(rng.uniform(-0.1, 1.1))),
            (float(rng.uniform(x0, x3)), float(rng.uniform(-0.1, 1.1))),
            (x3, float(rng.uniform(0.2, 0.9))),
        ]
        strokes.append(pts)
    return SignatureStyle(
        signatory_id=signatory_id,
        display_text=display,
        font_path=font_path,
        font_family=font_family,
        mode=mode,
        slant_deg=float(rng.uniform(-5, 25)),
        size_frac=float(rng.uniform(0.45, 0.7)),
        strokes=strokes,
        underline=bool(rng.random() < 0.5),
        stroke_px=float(rng.uniform(1.4, 2.6)),
    )


def _bezier(pts: list[tuple[float, float]], n: int = 60) -> np.ndarray:
    t = np.linspace(0.0, 1.0, n)[:, None]
    p = np.asarray(pts, dtype=np.float64)
    return ((1 - t) ** 3) * p[0] + 3 * ((1 - t) ** 2) * t * p[1] + 3 * (1 - t) * (t**2) * p[2] + (t**3) * p[3]


def draw_signature(
    img: Image.Image,
    box: Box,
    style: SignatureStyle,
    color_rgb: tuple[int, int, int],
    rng: np.random.Generator,
) -> Box | None:
    """Render one *sample* of a signatory's signature inside ``box``; returns the ink box."""
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    ss = 2  # supersample strokes for smooth anti-aliased curves
    mask = Image.new("L", (bw * ss, bh * ss), 0)
    draw = ImageDraw.Draw(mask)
    ink: Box | None = None
    if style.mode in ("name_scribble", "scribble"):
        for stroke in style.strokes:
            pts = [(x + rng.normal(0, 0.025), y + rng.normal(0, 0.05)) for x, y in stroke]
            curve = _bezier(pts)
            curve[:, 0] = np.clip(curve[:, 0], 0.0, 1.0) * (bw - 1) * ss
            curve[:, 1] = np.clip(curve[:, 1], 0.0, 1.0) * (bh - 1) * ss
            width = max(1, int(round(style.stroke_px * ss * rng.uniform(0.8, 1.2))))
            draw.line([tuple(map(float, pt)) for pt in curve], fill=255, width=width, joint="curve")
    if style.underline:
        yv = (0.85 + rng.normal(0, 0.03)) * bh * ss
        xa, xb = rng.uniform(0.05, 0.3) * bw * ss, rng.uniform(0.7, 0.98) * bw * ss
        draw.line([(xa, yv), ((xa + xb) / 2, yv + rng.normal(0, 3) * ss), (xb, yv - rng.uniform(0, 8) * ss)],
                  fill=255, width=max(1, int(style.stroke_px * ss)), joint="curve")
    small = mask.resize((bw, bh), Image.Resampling.LANCZOS)
    ink = union_box(ink, _paste_mask(img, small, x1, y1, color_rgb))
    if style.mode in ("name_scribble", "name"):
        p = HandParams(
            font_path=style.font_path,
            size_px=bh * style.size_frac * rng.uniform(0.92, 1.08),
            color_rgb=color_rgb,
            slant_deg=style.slant_deg + rng.normal(0, 2.0),
            slant_char_jitter_deg=2.5,
            size_jitter=0.07,
            wobble_px=bh * 0.04,
            wobble_period_px=bw * 0.4,
            wobble_phase=float(rng.uniform(0, 6.28)),
            drift_slope=float(rng.normal(-0.05, 0.03)),
            stroke_width=int(style.stroke_px > 2.2),
        )
        tx = x1 + bw * rng.uniform(0.03, 0.15)
        base = y1 + bh * rng.uniform(0.62, 0.75)
        ink = union_box(ink, draw_hand_text(img, style.display_text, tx, base, p, rng, max_width=bw * 0.92))
    return ink


def render_reference_signature(
    style: SignatureStyle, size: tuple[int, int], color_rgb: tuple[int, int, int], rng: np.random.Generator
) -> Image.Image:
    """Standalone reference specimen (white paper, small margin) for the mock bank."""
    w, h = size
    img = Image.new("RGB", (w, h), (250, 250, 247))
    draw_signature(img, (int(w * 0.04), int(h * 0.06), int(w * 0.96), int(h * 0.94)), style, color_rgb, rng)
    return img
