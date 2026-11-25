"""MICR code line composition and rendering (E-13B font or flagged fallback).

This renders the *appearance* of a MICR line only. Nothing here (or anywhere in
the system) verifies magnetic ink.

Line structure (as specified for this project):
    ⑆cheque_no(6)⑆ ⑈micr_code(9)⑈ account_short(6) txn_code(2)
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw
from pydantic import BaseModel

from .fonts import load_font, try_load

LOGGER = logging.getLogger(__name__)

TRANSIT = "⑆"  # ⑆
ON_US = "⑈"  # ⑈

# E-13B nominal geometry
E13B_CHAR_HEIGHT_MM = 2.97  # 0.117 in
E13B_PITCH_MM = 3.175  # 0.125 in


class MicrFields(BaseModel):
    cheque_number: str  # 6 digits
    micr_code: str  # 9 digits: city(3) bank(3) branch(3)
    account_short: str  # 6 digits
    txn_code: str  # 2 digits

    def text(self) -> str:
        return (
            f"{TRANSIT}{self.cheque_number}{TRANSIT} {ON_US}{self.micr_code}{ON_US} "
            f"{self.account_short} {self.txn_code}"
        )


class MicrFonts(BaseModel):
    mode: str  # "e13b" | "fallback"
    font_path: str | None
    symbol_font_path: str | None = None
    transit_char: str = "A"
    on_us_char: str = "C"


def resolve_micr_fonts(cfg: dict, fallback_regular: str | None, fallback_symbol: str | None) -> MicrFonts:
    path = cfg.get("micr_font_path")
    if path and Path(path).is_file() and try_load(path) is not None:
        return MicrFonts(
            mode="e13b", font_path=str(path),
            transit_char=str(cfg.get("transit_char", "A")), on_us_char=str(cfg.get("on_us_char", "C")),
        )
    LOGGER.warning(
        "MICR font not found at %r — rendering MICR with a monospaced FALLBACK (GT flag micr_font=fallback). "
        "Run `python -m synth.download_fonts` to fetch GnuMICR.", path,
    )
    return MicrFonts(mode="fallback", font_path=fallback_regular, symbol_font_path=fallback_symbol)


def draw_micr(
    img: Image.Image, fields: MicrFields, x_mm: float, baseline_mm: float, ppm: float, fonts: MicrFonts
) -> tuple[int, int, int, int] | None:
    """Draw the MICR line at fixed E-13B pitch; returns its tight bounding box (px)."""
    draw = ImageDraw.Draw(img)
    text = fields.text()
    pitch = E13B_PITCH_MM * ppm
    baseline = baseline_mm * ppm
    color = (18, 18, 18)
    if fonts.mode == "e13b" and fonts.font_path:
        # GnuMICR glyphs are 702/1000 em tall.
        font = load_font(fonts.font_path, round(E13B_CHAR_HEIGHT_MM * ppm / 0.702))
        sym_font = font
        mapping = {TRANSIT: fonts.transit_char, ON_US: fonts.on_us_char}
    else:
        font = load_font(fonts.font_path, round(E13B_CHAR_HEIGHT_MM * ppm / 0.72)) if fonts.font_path else None
        sym_font = load_font(fonts.symbol_font_path, round(E13B_CHAR_HEIGHT_MM * ppm / 0.72)) if fonts.symbol_font_path else font
        mapping = {}
    box: tuple[int, int, int, int] | None = None
    x = x_mm * ppm
    for ch in text:
        if ch != " ":
            glyph = mapping.get(ch, ch)
            f = sym_font if ch in (TRANSIT, ON_US) else font
            if f is None:
                draw.text((x, baseline - E13B_CHAR_HEIGHT_MM * ppm), glyph, fill=color)
                bb = (int(x), int(baseline - E13B_CHAR_HEIGHT_MM * ppm), int(x + pitch), int(baseline))
            else:
                draw.text((x, baseline), glyph, font=f, fill=color, anchor="ls")
                bb = tuple(int(v) for v in draw.textbbox((x, baseline), glyph, font=f, anchor="ls"))
            box = bb if box is None else (min(box[0], bb[0]), min(box[1], bb[1]), max(box[2], bb[2]), max(box[3], bb[3]))
        x += pitch
    return box
