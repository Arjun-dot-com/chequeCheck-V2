"""Amount in figures by digit segmentation + the handwritten-digit CNN (second, independent reading path).

Why: TrOCR-handwritten (trained on English text) imposes Western 3-digit grouping after commas
("7,00,000" -> "7,000,000") and reads the "/-" terminator as digits ("90,00024"). Here the field is read
geometrically and digit by digit, using only generic rules about how amounts are written:

1. ink mask: adaptive threshold; long printed rules (box borders) removed; when the handwriting is clearly
   chromatic (blue/green pen) the achromatic print (box, printed "Rs" glyph) is dropped. Recorded either way.
2. connected components, merged when they overlap horizontally (broken strokes of one digit).
3. digit band: top/bottom lines from the tall components' medians.
4. a COMMA (or period) = a small mark that starts in the lower part of the band;
   the TERMINATOR = trailing dash (flat, wide) and/or slash (tall, thin, slanted) after the last digit.
5. wide components (touching digits) are split at vertical-projection minima into round(width / digit width) parts.
6. each digit image -> digit CNN top-3 probabilities; candidate strings are combined over the options and
   scored by the PRODUCT of digit probabilities (a model score, uncalibrated).
7. if commas were seen, their positions must form a valid Indian (or international) grouping; candidates
   that violate it are dropped. A trailing thin piece that breaks the grouping is treated as the slash.

Nothing here knows any expected value; it never sees labels. Output: candidates for read_amount_figures
(source "digit_segmentation"); state is decided downstream (figures have no calibrated threshold, so a
segmentation read can only become confident through cross-field corroboration with the amount in words).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from .base import Candidate


@dataclass
class Comp:
    x0: int
    y0: int
    x1: int
    y1: int
    mask: np.ndarray = field(repr=False)  # full-crop boolean mask of this component

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    @property
    def h(self) -> int:
        return self.y1 - self.y0


def ink_mask(crop: np.ndarray, steps: list[dict]) -> np.ndarray:
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    ink = cv2.adaptiveThreshold(cv2.GaussianBlur(gray, (3, 3), 0), 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV,
                                max(15, (h // 2) | 1), 12)
    hor = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 5), 1)))
    ver = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(10, int(h * 0.75)))))
    rules = cv2.bitwise_or(hor, ver)
    ink = cv2.bitwise_and(ink, cv2.bitwise_not(cv2.dilate(rules, np.ones((3, 3), np.uint8))))
    used_colour = False
    if crop.ndim == 3:
        sat = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[:, :, 1]
        on = ink > 0
        if on.sum() > 50:
            coloured = (sat > 70) & on
            if coloured.sum() / on.sum() > 0.45:  # pen clearly chromatic: keep only pen ink
                ink = np.where(cv2.dilate(coloured.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0, ink, 0).astype(np.uint8)
                used_colour = True
    steps.append({"step": "figures_seg.ink", "rules_removed": True, "chromatic_pen_filter": used_colour})
    return ink


def components(ink: np.ndarray) -> list[Comp]:
    h, w = ink.shape
    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    comps = []
    min_area = max(6, int(h * h * 0.004))
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < min_area:
            continue
        comps.append(Comp(int(x), int(y), int(x + bw), int(y + bh), labels == i))
    comps.sort(key=lambda c: c.x0)
    merged: list[Comp] = []
    for c in comps:  # merge strokes that overlap horizontally (one digit drawn in two strokes)
        if merged:
            p = merged[-1]
            ov = min(p.x1, c.x1) - max(p.x0, c.x0)
            if ov > 0.6 * min(p.w, c.w):
                merged[-1] = Comp(min(p.x0, c.x0), min(p.y0, c.y0), max(p.x1, c.x1), max(p.y1, c.y1), p.mask | c.mask)
                continue
        merged.append(c)
    return merged


def _split_wide(c: Comp, parts: int) -> list[Comp]:
    """Split a touching-digits component at the lowest vertical-projection points."""
    sub = c.mask[:, c.x0:c.x1]
    prof = sub.sum(axis=0).astype(float)
    cuts = []
    for k in range(1, parts):
        target = int(c.w * k / parts)
        lo, hi = max(1, target - c.w // (3 * parts)), min(c.w - 1, target + c.w // (3 * parts))
        cuts.append(lo + int(np.argmin(prof[lo:hi])) if hi > lo else target)
    bounds = [0, *cuts, c.w]
    out = []
    for a, b in zip(bounds, bounds[1:]):
        m = np.zeros_like(c.mask)
        m[:, c.x0 + a:c.x0 + b] = c.mask[:, c.x0 + a:c.x0 + b]
        ys = np.nonzero(m.any(axis=1))[0]
        if len(ys):
            out.append(Comp(c.x0 + a, int(ys[0]), c.x0 + b, int(ys[-1]) + 1, m))
    return out


def _slant(c: Comp) -> float:
    ys, xs = np.nonzero(c.mask[c.y0:c.y1, c.x0:c.x1])
    if len(xs) < 5:
        return 0.0
    cov = np.cov(np.vstack([xs, ys]))
    angle = 0.5 * math.degrees(math.atan2(2 * cov[0, 1], cov[0, 0] - cov[1, 1]))
    return abs(90 - abs(angle))  # 0 = vertical stroke


def segment(crop: np.ndarray, steps: list[dict]) -> tuple[list[Comp], list[int], dict]:
    """-> (digit components left->right, indices of digits that are FOLLOWED by a comma, info)."""
    ink = ink_mask(crop, steps)
    comps = components(ink)
    info: dict = {"n_components": len(comps)}
    if not comps:
        return [], [], info
    tall = [c for c in comps if c.h >= 0.6 * max(x.h for x in comps)]
    top = float(np.median([c.y0 for c in tall]))
    bottom = float(np.median([c.y1 for c in tall]))
    band = max(1.0, bottom - top)
    # digit width from "round" glyphs only: thin 1s and slashes would bias it low and over-split merged zeros
    round_w = [c.w for c in tall if c.w > 0.45 * c.h] or [c.w for c in tall]
    dw = float(np.median(round_w))
    info.update({"band_top": top, "band_bottom": bottom, "digit_width": dw})
    kinds: list[str] = []
    for c in comps:
        flat = c.h < 0.35 * band and c.w > 1.3 * c.h
        small = c.h < 0.6 * band and c.w < 0.8 * dw
        if flat:
            kinds.append("dash")
        elif small and c.y0 > top + 0.35 * band:
            kinds.append("comma")  # starts low in the band: comma / period
        elif small:
            kinds.append("mark")   # short and high: printed currency glyph, stray mark, ascender fragment
        else:
            kinds.append("digit")
    # trailing terminator: dashes/marks after the last digit, then the slash before them
    dash_seen = False
    while kinds and kinds[-1] in ("dash", "comma", "mark"):
        dash_seen |= kinds[-1] == "dash"
        kinds.pop(); comps = comps[:-1]
        info.setdefault("terminator", []).append("dash/mark")
    if comps and kinds[-1] == "digit":
        last = comps[-1]
        thin = last.w < 0.75 * dw
        rises = last.y0 < top - 0.12 * band  # the slash of "/-" usually rises above the digits
        if thin and (dash_seen or rises or _slant(last) > 12):
            kinds.pop(); comps = comps[:-1]
            info.setdefault("terminator", []).append("slash")
    # a printed currency glyph sits at the far left and does not reach the digits' baseline
    if comps and kinds[0] == "digit" and comps[0].y1 < bottom - 0.22 * band and comps[0].w < 0.9 * dw:
        kinds[0] = "mark"
        info["leading_mark"] = "left glyph above baseline (currency symbol?) ignored"
    digits: list[Comp] = []
    comma_after: list[int] = []
    for c, k in zip(comps, kinds):
        if k == "comma":
            if digits:
                comma_after.append(len(digits) - 1)
            continue
        if k in ("dash", "mark"):
            continue
        n = max(1, round(c.w / dw)) if c.w > 1.45 * dw else 1
        digits.extend(_split_wide(c, n) if n > 1 else [c])
    info.update({"n_digits": len(digits), "comma_after": comma_after})
    steps.append({"step": "figures_seg.segment", **{k: v for k, v in info.items() if k not in ("band_top", "band_bottom")}})
    return digits, comma_after, info


def digits_only_image(crop: np.ndarray, steps: list[dict] | None = None) -> tuple[np.ndarray | None, dict]:
    """Re-render the field with ONLY the digit strokes (commas, marks, printed glyphs, box rules and the "/-"
    terminator erased), black on white with a margin. Returns (image or None, info incl. comma count)."""
    st: list[dict] = []
    digits, comma_after, info = segment(crop, st)
    if not digits:
        return None, info
    if comma_after and not grouping_ok(len(digits), comma_after) and grouping_ok(len(digits) - 1, comma_after) \
            and digits[-1].w < 0.8 * info["digit_width"]:
        digits = digits[:-1]  # trailing thin piece that breaks the grouping = the slash of "/-"
        info["terminator_by_grouping"] = True
    keep = np.zeros(crop.shape[:2], bool)
    for d in digits:
        keep |= d.mask
    ys, xs = np.nonzero(keep)
    pad = max(6, (int(ys.max()) - int(ys.min())) // 4)
    sub = keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    img = cv2.copyMakeBorder(np.where(sub, 0, 255).astype(np.uint8), pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
    img = cv2.GaussianBlur(img, (3, 3), 0)  # soften binarisation edges (closer to a pen line for the recogniser)
    info["n_commas"] = len(comma_after)
    if steps is not None:
        steps.extend(st)
        steps.append({"step": "figures_seg.digits_only_image", "erased": ["commas", "marks", "terminator", "rules"],
                      "n_commas_seen": len(comma_after)})
    return img, info


def digit_count_consistent(n_digits: int, n_commas: int) -> bool | None:
    """Evidence only: with k commas, Indian grouping has 2k+1..2k+2 digits... (k=1: 4-5, k=2: 6-7, k=3: 8-9);
    international has 3k+1..3k+3. None when no comma was seen (no evidence either way)."""
    if n_commas == 0:
        return None
    return 2 * n_commas + 2 <= n_digits <= 2 * n_commas + 3 or 3 * n_commas + 1 <= n_digits <= 3 * n_commas + 3


def grouping_ok(n_digits: int, comma_after: list[int]) -> bool:
    """Commas must sit where Indian (..,XX,XX,XXX) or international (..,XXX,XXX) grouping puts them."""
    if not comma_after:
        return True
    pos_from_right = sorted(n_digits - 1 - i for i in comma_after)  # digits to the right of each comma
    if pos_from_right[0] != 3:
        return False
    indian = all(b - a == 2 for a, b in zip(pos_from_right, pos_from_right[1:]))
    intl = all(b - a == 3 for a, b in zip(pos_from_right, pos_from_right[1:]))
    return (indian or intl) and pos_from_right[-1] < n_digits


def read_figures_by_segmentation(crop: np.ndarray, digit_model, top_n: int = 5, steps: list[dict] | None = None) -> list[Candidate]:  # noqa: ANN001
    steps = steps if steps is not None else []
    digits, comma_after, info = segment(crop, steps)
    if not digits or len(digits) > 12:
        steps.append({"step": "figures_seg.result", "reason": f"unusable segmentation ({len(digits)} digits)"})
        return []
    # A trailing extra digit that breaks an otherwise valid grouping is the slash of "/-" (common when it touches
    # the last zero): keep that interpretation as an ALTERNATIVE, never silently.
    variants = [(digits, comma_after, "as segmented")]
    if comma_after and not grouping_ok(len(digits), comma_after):
        if grouping_ok(len(digits) - 1, comma_after):
            variants.append((digits[:-1], comma_after, "trailing piece read as terminator slash"))
        else:  # comma detection is the least reliable step: fall back to the digit string alone (recorded)
            variants.append((digits, [], "commas ignored: detected commas do not form a valid grouping"))
    out: list[Candidate] = []
    for ds, ca, how in variants:
        if not grouping_ok(len(ds), ca):
            continue
        # dark digit on white with a margin - the input convention of the digit CNN's normalise_digit()
        cells = [cv2.copyMakeBorder(np.where(d.mask[d.y0:d.y1, d.x0:d.x1], 0, 255).astype(np.uint8), 4, 4, 4, 4,
                                    cv2.BORDER_CONSTANT, value=255) for d in ds]
        opts = digit_model.options(cells, top=2)
        for combo in itertools.islice(itertools.product(*opts), 4096):
            s = "".join(d for d, _ in combo)
            if s[0] == "0":
                continue
            text = "".join(ch + ("," if i in ca else "") for i, ch in enumerate(s))
            score = math.prod(p for _, p in combo)
            out.append(Candidate(text=text, score=score, meta={"source": "digit_segmentation", "interpretation": how,
                                                               "per_digit": [[o for o in op] for op in opts]}))
    out.sort(key=lambda c: -(c.score or 0))
    seen, uniq = set(), []
    for c in out:
        if c.text not in seen:
            seen.add(c.text)
            uniq.append(c)
    steps.append({"step": "figures_seg.result", "n_candidates": len(uniq), "variants": [v[2] for v in variants],
                  "scoring": "product of digit-CNN probabilities (uncalibrated)"})
    return uniq[:top_n]
