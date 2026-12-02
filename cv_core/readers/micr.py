"""OPTICAL reader for the E-13B MICR code line.

This reads the *printed shapes* of E-13B characters from an image. It does NOT and
cannot verify magnetic ink — every result says "optical read". Nothing downstream may
treat it as magnetic MICR verification.

Method: render reference glyphs from the configured E-13B font, estimate the character
pitch from the line height (E-13B is fixed pitch: 0.125 in per 0.117 in height), find the
cell grid phase, and classify each cell by normalised cross-correlation against the
reference cells. Score per character = best correlation; line confidence = weakest char.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel

from .base import Candidate, ReadResult, Thresholds, finalize

TRANSIT, ON_US, AMOUNT, DASH = "⑆", "⑈", "⑇", "⑉"
REF_H = 48  # reference glyph height (px)
OPTICAL_NOTE = "optical read of E-13B glyph shapes; magnetic ink is NOT verified"

# Layouts: the P1 synthetic layout and the common Indian CTS layout.
LAYOUTS: dict[str, re.Pattern[str]] = {
    "synthetic_v1": re.compile(rf"^{TRANSIT}(?P<chq>\d{{6}}){TRANSIT} ?{ON_US}(?P<code>\d{{9}}){ON_US} ?(?P<acct>\d{{6}}) ?(?P<tc>\d{{2}})$"),
    "india_cts": re.compile(rf"^{ON_US}(?P<chq>\d{{6}}){ON_US} ?(?P<code>\d{{9}}){TRANSIT} ?(?P<acct>\d{{6}}){ON_US} ?(?P<tc>\d{{2}})$"),
    # Phase 5: real leaves (e.g. Canara in IDRBT) print no account field in the MICR band
    "india_cts_no_account": re.compile(rf"^{ON_US}(?P<chq>\d{{6}}){ON_US} ?(?P<code>\d{{9}}){TRANSIT} ?(?P<tc>\d{{2}})$"),
}


class GlyphSet(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    labels: list[str]
    cells: list[np.ndarray]  # each REF_H x pitch, float32 ink in [0,1]
    pitch_ratio: float  # advance / glyph height


@lru_cache(maxsize=4)
def build_glyphs(font_path: str, transit: str = "A", on_us: str = "C", amount: str = "B", dash: str = "D") -> GlyphSet:
    if not Path(font_path).is_file():
        raise FileNotFoundError(f"E-13B font not found: {font_path}")
    size = round(REF_H / 0.702)  # GnuMICR glyphs are 702/1000 em tall
    font = ImageFont.truetype(font_path, size)
    mapping = {**{d: d for d in "0123456789"}, TRANSIT: transit, ON_US: on_us, AMOUNT: amount, DASH: dash}
    adv = int(round(font.getlength("0")))
    labels, cells = [], []
    for label, ch in mapping.items():
        img = Image.new("L", (adv, REF_H + 4), 0)
        ImageDraw.Draw(img).text((0, REF_H + 1), ch, font=font, fill=255, anchor="ls")
        arr = np.asarray(img, np.float32)[1:REF_H + 1] / 255.0
        labels.append(label)
        cells.append(arr)
    return GlyphSet(labels=labels, cells=cells, pitch_ratio=adv / REF_H)


def _glyph_line(crop: np.ndarray) -> tuple[np.ndarray | None, dict]:
    """Binary image containing only the MICR glyph line, deskewed. Robust to background/edges in the crop.

    1. adaptive binarisation (local contrast, so a dark desk is not 'ink')
    2. keep glyph-shaped components (not touching the crop border, not long/flat edges)
    3. character height H = upper-quartile component height; baseline = line fit through tall glyphs
    4. rotate to horizontal; keep only components sitting on that line
    """
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    block = max(15, (min(h, w) // 2) | 1)
    inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 15)
    n, labels, stats, cents = cv2.connectedComponentsWithStats(inv, connectivity=8)
    comps = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < 6 or bh < 4:
            continue
        if x == 0 or y == 0 or x + bw >= w or y + bh >= h:
            continue  # touches the crop border -> leaf edge / background, not a glyph
        if bw > 1.5 * bh and bw > 0.2 * w:
            continue  # long horizontal stroke (edge, rule)
        comps.append((i, x, y, bw, bh, cents[i]))
    if len(comps) < 5:
        return None, {"error": f"only {len(comps)} glyph-like components"}
    heights = np.array([c[4] for c in comps], float)
    H = float(np.percentile(heights, 75))
    tall = [c for c in comps if c[4] >= 0.7 * H]
    if len(tall) < 4:
        return None, {"error": "too few full-height glyphs"}
    xs = np.array([c[5][0] for c in tall])
    ys = np.array([c[1 + 1] + c[4] for c in tall], float)  # bottoms (baseline)
    slope, icpt = np.polyfit(xs, ys, 1)
    resid = np.abs(ys - (slope * xs + icpt))
    if (resid < 0.3 * H).sum() >= 4:  # refit on inliers
        slope, icpt = np.polyfit(xs[resid < 0.3 * H], ys[resid < 0.3 * H], 1)
    keep = np.zeros_like(inv)
    for i, x, y, bw, bh, (cx, cy) in comps:
        base_at = slope * cx + icpt
        if y + bh <= base_at + 0.35 * H and y >= base_at - 1.3 * H:
            keep[labels == i] = 255
    angle = float(np.degrees(np.arctan(slope)))
    if 0.2 <= abs(angle) <= 15:
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        keep = cv2.warpAffine(keep, m, (w, h), flags=cv2.INTER_NEAREST)
    return keep, {"angle_deg": round(angle, 3), "char_height_est": round(H, 1), "n_components": len(comps)}


class CharRead(BaseModel):
    label: str
    score: float
    second: str
    second_score: float
    x: int


def segment_and_classify(crop: np.ndarray, glyphs: GlyphSet) -> tuple[list[CharRead | None], dict]:
    """Returns per-cell reads (None = blank cell) and diagnostics."""
    b, diag0 = _glyph_line(crop)
    if b is None:
        return [], diag0
    rows = np.where(b.max(axis=1) > 0)[0]
    cols_any = np.where(b.max(axis=0) > 0)[0]
    if len(rows) < 3 or len(cols_any) < 3:
        return [], {"error": "no ink", **diag0}
    # line band: rows covered by at least a few percent of the line's ink (robust to stray specks)
    prof_r = (b > 0).sum(axis=1)
    band_rows = np.where(prof_r > 0.05 * prof_r.max())[0]
    top, bot = int(band_rows[0]), int(band_rows[-1]) + 1
    band = (b[top:bot] > 0).astype(np.float32)
    H = bot - top
    angle = diag0.get("angle_deg", 0.0)
    est = H * glyphs.pitch_ratio
    profile = band.sum(axis=0)
    x_start, x_end = int(cols_any[0]), int(cols_any[-1]) + 1
    # joint (pitch, phase) grid search: least mean ink on cell boundaries. Pitch is searched
    # around the height-based estimate because a 1 px pitch error drifts ~1 cell over 30 chars.
    best_phase, best_cost, pitch = 0.0, math.inf, est
    for p in np.linspace(0.9 * est, 1.1 * est, 41):
        for phase in np.arange(0, p, 0.5):
            xs = np.arange(x_start - phase, x_end + p, p)
            idx = np.clip(np.round(xs).astype(int), 0, band.shape[1] - 1)
            cost = float(profile[idx].mean())
            if cost < best_cost - 1e-9:
                best_phase, best_cost, pitch = float(phase), cost, float(p)
    scale = REF_H / H
    reads: list[CharRead | None] = []
    x = x_start - best_phase
    while x < x_end:
        x0, x1 = int(round(x)), int(round(x + pitch))
        cell = band[:, max(0, x0):min(band.shape[1], x1)]
        if cell.size == 0 or cell.mean() < 0.01:
            reads.append(None)
        else:
            pad = int(round(pitch * 0.15))
            win = band[:, max(0, x0 - pad):min(band.shape[1], x1 + pad)]
            win = cv2.resize(win, (max(1, int(round(win.shape[1] * scale))), REF_H), interpolation=cv2.INTER_AREA)
            scores = []
            for label, tmpl in zip(glyphs.labels, glyphs.cells):
                if win.shape[1] < tmpl.shape[1]:
                    win_p = np.pad(win, ((0, 0), (0, tmpl.shape[1] - win.shape[1])))
                else:
                    win_p = win
                r = cv2.matchTemplate(win_p, tmpl, cv2.TM_CCOEFF_NORMED)
                scores.append((float(np.nan_to_num(r).max()), label))
            scores.sort(reverse=True)
            reads.append(CharRead(label=scores[0][1], score=scores[0][0], second=scores[1][1],
                                  second_score=scores[1][0], x=x0))
        x += pitch
    return reads, {"angle_deg": angle, "line_height_px": H, "pitch_px": round(pitch, 2), "grid_phase": best_phase}


def to_text(reads: list[CharRead | None], swap: dict[int, str] | None = None) -> str:
    out = []
    for i, r in enumerate(reads):
        if r is None:
            out.append(" ")
        else:
            out.append((swap or {}).get(i, r.label))
    return re.sub(r" +", " ", "".join(out)).strip()


def parse_micr(text: str) -> tuple[dict[str, str] | None, str | None]:
    for name, pat in LAYOUTS.items():
        m = pat.match(text)
        if m:
            chq, code, acct, tc = m.group("chq"), m.group("code"), m.groupdict().get("acct"), m.group("tc")
            return {"layout": name, "cheque_number": chq, "micr_code": code, "city_code": code[:3],
                    "bank_code": code[3:6], "branch_code": code[6:], "account_short": acct, "txn_code": tc}, None
    return None, f"does not match a known MICR layout: {text!r}"


class MicrReader:
    def __init__(self, font_path: str, transit: str = "A", on_us: str = "C", amount: str = "B", dash: str = "D") -> None:
        self.glyphs = build_glyphs(font_path, transit, on_us, amount, dash)
        self.model_id = f"e13b-template-ncc:{Path(font_path).name}"

    def read(self, crop: np.ndarray, thresholds: Thresholds, provenance: list[dict] | None = None) -> ReadResult:
        steps = list(provenance or [])
        reads, diag = segment_and_classify(crop, self.glyphs)
        steps.append({"step": "micr.optical_segment_classify", **diag, "note": OPTICAL_NOTE})
        result = ReadResult(field="micr_line", state="uncertain", model_ids=[self.model_id], provenance=steps,
                            reasons=[OPTICAL_NOTE])
        chars = [(i, r) for i, r in enumerate(reads) if r is not None]
        if not chars:
            result.state = "not_detected"
            result.reasons.append("no MICR characters found")
            return result
        # candidate 0: best labels; then swap each of the 3 weakest chars to its 2nd choice
        weakest = sorted(chars, key=lambda ir: ir[1].score - ir[1].second_score)[:3]
        variants: list[tuple[dict[int, str], float]] = [({}, min(r.score for _, r in chars))]
        for i, r in weakest:
            sc = min([r.second_score] + [rr.score for j, rr in chars if j != i])
            variants.append(({i: r.second}, sc))
        for swap, score in variants:
            text = to_text(reads, swap)
            parsed, err = parse_micr(text)
            result.candidates.append(Candidate(text=text, score=float(np.clip(score, 0.0, 1.0)), parsed=parsed,
                                               parse_error=err, meta={"swap": {str(k): v for k, v in swap.items()}}))
        result.raw_text = result.candidates[0].text
        valid = [c for c in result.candidates if c.parsed]
        if valid:
            best = max(valid, key=lambda c: c.score or 0)
            result.value_normalised, result.confidence = best.parsed, best.score
            if best is not result.candidates[0]:
                result.reasons.append(f"best-label string did not parse ({result.candidates[0].parse_error}); used 2nd-choice variant")
        else:
            result.reasons.append(result.candidates[0].parse_error or "no valid layout")
        return finalize(result, thresholds)
