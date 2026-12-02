"""Relative field-arrangement relations (Phase 7) - used by the format-specific arrangement rules (CT-01, ID-02)
and by eval/rule_applicability.py, which measures on dev/train data whether each relation holds for a format.

Relations are RELATIVE (field vs field), never absolute page fractions, so they survive photos with background,
scale and translation. Only boxes found by the detector count: a template-fallback box is placed by the format's
template and would "confirm" the template by construction.
Each relation returns True / False, or None when a needed detector box is missing.
"""

from __future__ import annotations

Box = list[float]


def _c(b: Box) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def detector_boxes(geometry: dict[str, dict] | None) -> dict[str, Box]:
    return {k: list(v["box"]) for k, v in (geometry or {}).items() if v.get("source") == "detector" and v.get("box")}


def micr_bottom(det: dict[str, Box], width: float) -> bool | None:
    """The MICR line's centre is below every other detected field's centre (needs MICR + at least 2 others)."""
    if "micr_line" not in det or len(det) < 3:
        return None
    my = _c(det["micr_line"])[1]
    return all(_c(b)[1] < my for k, b in det.items() if k != "micr_line")


def date_top_right(det: dict[str, Box], width: float) -> bool | None:
    """The date is right of the payee line and above the amount-in-words line."""
    if not all(k in det for k in ("date", "payee", "amount_words")):
        return None
    dx, dy = _c(det["date"])
    return dx > _c(det["payee"])[0] and dy < _c(det["amount_words"])[1]


def sig_above_micr(det: dict[str, Box], width: float) -> bool | None:
    """The signature is above the MICR line and in the right half of the image."""
    if not all(k in det for k in ("signature", "micr_line")):
        return None
    sx, sy = _c(det["signature"])
    return sy < _c(det["micr_line"])[1] and sx > width / 2


RELATIONS = {"micr_bottom": micr_bottom, "date_top_right": date_top_right, "sig_above_micr": sig_above_micr}
RELATION_FIELDS = {"micr_bottom": ["micr_line"], "date_top_right": ["date", "payee", "amount_words"],
                   "sig_above_micr": ["signature", "micr_line"]}


def evaluate(geometry: dict[str, dict] | None, width: float, names: list[str] | None = None) -> dict[str, bool | None]:
    det = detector_boxes(geometry)
    return {n: RELATIONS[n](det, width) for n in (names or list(RELATIONS))}
