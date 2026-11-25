"""Cheque date reader: per-box digits when the 8 date boxes are found, else whole line.

Candidates must be valid calendar dates (DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY or DDMMYYYY)
within the configured year range. Output: ISO date string.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
import re

import cv2
import numpy as np

from .base import Candidate, ReadResult, Thresholds, finalize

DIGIT_LOOKALIKE = {"O": "0", "o": "0", "D": "0", "Q": "0", "l": "1", "I": "1", "|": "1", "i": "1", "/": "1",
                   "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2", "g": "9", "q": "9", "T": "7"}


def find_date_boxes(crop: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Find exactly 8 similar, horizontally aligned box cells in the date crop (x1,y1,x2,y2) or []."""
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    th = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 10)
    # keep only long thin strokes (box borders), drop handwriting blobs
    hor = cv2.morphologyEx(th, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(10, w // 20), 1)))
    ver = cv2.morphologyEx(th, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, h // 3))))
    grid = cv2.bitwise_or(hor, ver)
    cells_mask = cv2.bitwise_not(grid)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cells_mask, connectivity=4)
    cands = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if x == 0 or y == 0 or x + bw >= w or y + bh >= h:
            continue  # touches crop border -> outside the grid
        if bh < h * 0.3 or bw < w / 20 or bw > w / 5 or not 0.4 <= bw / bh <= 2.0:
            continue
        cands.append((int(x), int(y), int(x + bw), int(y + bh)))
    if len(cands) < 8:
        return []
    cands.sort(key=lambda b: b[0])
    # choose 8 consecutive cells with the most uniform width
    best: list[tuple[int, int, int, int]] = []
    best_cv = 1e9
    for s in range(len(cands) - 7):
        grp = cands[s:s + 8]
        widths = np.array([b[2] - b[0] for b in grp], float)
        tops = np.array([b[1] for b in grp], float)
        cv = widths.std() / widths.mean() + tops.std() / max(1.0, widths.mean())
        if cv < best_cv:
            best, best_cv = grp, cv
    return best if best_cv < 0.25 else []


def remove_box_lines(crop: np.ndarray) -> np.ndarray:
    """White out long horizontal/vertical printed strokes (box grid) so a line recogniser sees only digits."""
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    th = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 10)
    hor = cv2.morphologyEx(th, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(10, w // 12), 1)))
    ver = cv2.morphologyEx(th, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, int(h * 0.6)))))
    mask = cv2.dilate(cv2.bitwise_or(hor, ver), np.ones((3, 3), np.uint8))
    out = crop.copy()
    out[mask > 0] = 255
    return out


def parse_date_text(text: str, year_min: int = 2000, year_max: int = 2099,
                    window: tuple[dt.date, dt.date] | None = None) -> tuple[str | None, str | None, list[str]]:
    """-> (iso_date, error, normalisation_steps). ``window`` = plausible [start, end] dates (inclusive)."""
    steps: list[str] = []
    t = (text or "").strip()
    if not t:
        return None, "empty text", steps
    m = re.fullmatch(r"\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4})\s*", t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        steps.append("separated D/M/Y form")
    else:
        digits = "".join(DIGIT_LOOKALIKE.get(ch, ch) for ch in re.sub(r"[\s.,/\-]", "", t))
        if digits != re.sub(r"[\s.,/\-]", "", t):
            steps.append("digit look-alike correction")
        if not re.fullmatch(r"\d{8}", digits):
            return None, f"not 8 digits: {digits!r}", steps
        d, mo, y = int(digits[:2]), int(digits[2:4]), int(digits[4:])
        steps.append("DDMMYYYY form")
    if not year_min <= y <= year_max:
        return None, f"year {y} outside {year_min}-{year_max}", steps
    try:
        date = dt.date(y, mo, d)
    except ValueError:
        return None, f"invalid calendar date {d:02d}-{mo:02d}-{y}", steps
    if window is not None and not window[0] <= date <= window[1]:
        return None, f"{date.isoformat()} outside plausible window {window[0].isoformat()}..{window[1].isoformat()}", steps
    return date.isoformat(), None, steps


def date_window(reference: dt.date, months_before: int = 6, months_after: int = 6) -> tuple[dt.date, dt.date]:
    """[reference - months_before, reference + months_after] (calendar months)."""
    from validation.rules_catalogue import add_months

    return add_months(reference, -months_before), add_months(reference, months_after)


def digit_options(cands: list[Candidate], top: int = 3) -> list[tuple[str, float]]:
    """Per-box (digit, score) options from recogniser candidates (first digit-like char)."""
    out: dict[str, float] = {}
    for c in cands:
        s = "".join(DIGIT_LOOKALIKE.get(ch, ch) for ch in c.text.strip())
        dig = next((ch for ch in s if ch.isdigit()), None)
        if dig is not None and c.score is not None and c.score > out.get(dig, -1):
            out[dig] = c.score
    return sorted(out.items(), key=lambda kv: -kv[1])[:top]


def combine_box_digits(options: list[list[tuple[str, float]]], year_min: int, year_max: int,
                       top_n: int = 5, scoring: str = "geomean", window: tuple[dt.date, dt.date] | None = None,
                       source: str = "per_box") -> list[Candidate]:
    """Search per-box digit options for VALID dates (calendar + optional window).

    scoring="product": sequence confidence = product of the 8 digit probabilities (CNN softmax);
    scoring="geomean": geometric mean (TrOCR per-box scores, legacy path).
    """
    if len(options) != 8 or any(not o for o in options):
        return []
    out: list[Candidate] = []
    for combo in itertools.product(*options):
        digits = "".join(d for d, _ in combo)
        iso, err, _ = parse_date_text(digits, year_min, year_max, window)
        if iso is None:
            continue
        logsum = sum(math.log(max(s, 1e-12)) for _, s in combo)
        score = math.exp(logsum) if scoring == "product" else math.exp(logsum / 8)
        out.append(Candidate(text=digits, score=score, parsed=iso, meta={"source": source, "scoring": scoring}))
    out.sort(key=lambda c: -(c.score or 0))
    return out[:top_n]


def read_date(box_candidates: list[Candidate] | None, line_candidates: list[Candidate], thresholds: Thresholds,
              model_ids: list[str] | None = None, provenance: list[dict] | None = None,
              year_min: int = 2000, year_max: int = 2099, window: tuple[dt.date, dt.date] | None = None,
              prefer_boxes: bool = False) -> ReadResult:
    """``box_candidates``: already-combined per-box date candidates (or None if boxes not found).

    prefer_boxes=True (digit-CNN path): the best valid per-box candidate is used whenever one exists;
    whole-line TrOCR is only the fallback. Otherwise the best-scoring valid candidate of either path wins.
    """
    steps = list(provenance or [])
    for c in line_candidates:
        iso, err, norm = parse_date_text(c.text, year_min, year_max, window)
        c.parsed, c.parse_error = iso, err
        c.meta.update({"source": "whole_line", "normalisation": norm})
    result = ReadResult(field="date", state="uncertain", model_ids=model_ids or [], provenance=steps)
    steps.append({"step": "date.per_box", "n_valid_dates": len(box_candidates)} if box_candidates
                 else {"step": "date.per_box", "skipped": "8 boxes not found or no valid date from boxes"})
    if window is not None:
        steps.append({"step": "date.window", "from": window[0].isoformat(), "to": window[1].isoformat()})
    valid_line = [c for c in line_candidates if c.parsed]
    if prefer_boxes and box_candidates:
        pool = list(box_candidates)
    else:
        pool = (box_candidates or []) + valid_line
    chosen: Candidate | None = max(pool, key=lambda c: c.score or 0) if pool else None
    if chosen is not None:
        steps.append({"step": "date.select", "source": chosen.meta.get("source"), "text": chosen.text})
    result.candidates = (box_candidates or []) + line_candidates
    if not result.candidates:
        result.state = "not_detected"
        result.reasons.append("recogniser returned no candidates")
        return result
    if chosen is None:
        result.raw_text = line_candidates[0].text if line_candidates else None
        result.reasons.append("no candidate is a valid calendar date")
        return finalize(result, thresholds)
    result.raw_text, result.value_normalised, result.confidence = chosen.text, chosen.parsed, chosen.score
    other = {c.parsed for c in (box_candidates or []) + valid_line
             if c.parsed != chosen.parsed and c.meta.get("source") != chosen.meta.get("source")}
    if other:
        result.reasons.append(f"other read path disagrees: {sorted(other)[:3]}")
    return finalize(result, thresholds)
