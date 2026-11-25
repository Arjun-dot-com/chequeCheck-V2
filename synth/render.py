"""Render a CTS-2010-style cheque (printed template + optional handwriting).

Layout is defined in millimetres on a 202 x 92 mm leaf and scaled by
``px_per_mm`` so the same code renders ~200 DPI training images and 300 DPI
printable blank templates. Approximate CTS-2010 zones; not a certified layout.
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, ConfigDict

from .fonts import load_font
from .handwriting import Box, HandParams, SignatureStyle, draw_hand_text, draw_signature, fit_lines, union_box
from .micr import MicrFields, MicrFonts, draw_micr
from .names import FictionalBank

W_MM, H_MM = 202.0, 92.0
SPECIMEN_TEXT = "SYNTHETIC SPECIMEN - FICTIONAL BANK - NOT A NEGOTIABLE INSTRUMENT"

# Layout (mm)
DATE_BOX_X0, DATE_BOX_Y0, DATE_BOX_W, DATE_BOX_H = 148.0, 7.0, 6.0, 7.0
PAY_BASE, PAY_LINE_X0, PAY_LINE_X1 = 25.0, 15.0, 172.0
WORDS1_BASE, WORDS2_BASE = 34.0, 43.0
WORDS1_X0, WORDS_X1, WORDS2_X0 = 25.0, 145.0, 7.0
AMT_BOX = (150.0, 30.0, 196.0, 40.0)
ACC_LABEL_BASE = 53.0
SIGN_AREA = (130.0, 49.0, 197.0, 69.0)
MICR_BAND_Y = 76.0
MICR_X, MICR_BASE = 44.0, 85.6


class PrintedStyle(BaseModel):
    regular_path: str | None
    bold_path: str | None
    family: str
    rupee_font_path: str | None  # None -> "Rs." printed instead of the ₹ glyph
    bank_color: tuple[int, int, int]
    tint_color: tuple[int, int, int]


class HandwrittenContent(BaseModel):
    payee: str
    words: str
    figures: str
    date: dt.date
    fonts: dict[str, tuple[str, str]]  # role -> (family, path) for payee/words/figures/date/crossing
    ink_rgb: tuple[int, int, int]
    signature: SignatureStyle
    strike_bearer: bool
    crossing: bool
    crossing_text: str | None
    words_force_break: bool
    params: dict[str, float]  # sampled writer params (slant, size factors, ...)


class ChequeSpec(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    bank: FictionalBank
    branch: str
    city: str
    state: str
    ifsc: str
    account_number: str
    account_type: str
    holders: list[str]
    micr: MicrFields
    micr_fonts: MicrFonts | None = None
    printed: PrintedStyle
    pantograph_seed: int
    specimen_mark: bool = True
    hand: HandwrittenContent | None = None  # None -> blank template


class RenderResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    image: Image.Image
    boxes: dict[str, Box]
    words_lines: list[str]
    flags: dict[str, object]


def _font(path: str | None, size_px: float) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if path:
        return load_font(path, round(size_px))
    return ImageFont.load_default(size=max(6, round(size_px)))


def _pantograph(w: int, h: int, tint: tuple[int, int, int], seed: int, ppm: float) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) / ppm  # mm
    f1, f2, f3 = rng.uniform(0.35, 0.7), rng.uniform(0.05, 0.12), rng.uniform(0.3, 0.6)
    a1, a2 = rng.uniform(2.0, 5.0), rng.uniform(2.0, 5.0)
    ph = rng.uniform(0, 6.28, size=3).astype(np.float32)
    v1 = np.sin(xx * f1 + a1 * np.sin(yy * f2 + ph[0]) + ph[1])
    v2 = np.sin(yy * f3 + a2 * np.sin(xx * f2 * 1.3 + ph[2]))
    lines = np.clip(1.0 - np.abs(v1 * v2) / 0.12, 0.0, 1.0) * 0.55
    grad = 0.18 + 0.12 * (xx / W_MM)
    strength = np.clip(lines + grad, 0.0, 1.0)[..., None]
    paper = np.array([253, 252, 248], dtype=np.float32)
    tint_arr = np.array(tint, dtype=np.float32)
    out = paper * (1.0 - strength * 0.35) + tint_arr * (strength * 0.35)
    out[int(MICR_BAND_Y * ppm):, :, :] = paper  # MICR clear band stays clean
    return out.clip(0, 255).astype(np.uint8)


def _text(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font, fill, anchor: str = "ls") -> Box:  # noqa: ANN001
    draw.text(xy, text, font=font, fill=fill, anchor=anchor)
    return tuple(int(v) for v in draw.textbbox(xy, text, font=font, anchor=anchor))  # type: ignore[return-value]


def _logo(draw: ImageDraw.ImageDraw, bank: FictionalBank, ppm: float, color: tuple[int, int, int], bold: str | None) -> None:
    x0, y0, s = 6 * ppm, 4 * ppm, 10 * ppm
    cx, cy = x0 + s / 2, y0 + s / 2
    if bank.logo_shape == "circle":
        draw.ellipse([x0, y0, x0 + s, y0 + s], fill=color)
    elif bank.logo_shape == "diamond":
        draw.polygon([(cx, y0), (x0 + s, cy), (cx, y0 + s), (x0, cy)], fill=color)
    elif bank.logo_shape == "triangle":
        draw.polygon([(cx, y0), (x0 + s, y0 + s), (x0, y0 + s)], fill=color)
    else:
        draw.rounded_rectangle([x0, y0, x0 + s, y0 + s], radius=s * 0.2, fill=color)
    initials = "".join(w[0] for w in bank.name.split()[:2])
    draw.text((cx, cy + s * 0.05), initials, font=_font(bold, s * 0.38), fill=(255, 255, 255), anchor="mm")


def render_cheque(spec: ChequeSpec, ppm: float, rng: np.random.Generator) -> RenderResult:
    W, H = round(W_MM * ppm), round(H_MM * ppm)
    pr = spec.printed
    img = Image.fromarray(_pantograph(W, H, pr.tint_color, spec.pantograph_seed, ppm), "RGB")
    draw = ImageDraw.Draw(img)
    ink_print = (35, 35, 45)
    reg = lambda mm: _font(pr.regular_path, mm * ppm)  # noqa: E731
    bold = lambda mm: _font(pr.bold_path, mm * ppm)  # noqa: E731
    boxes: dict[str, Box] = {}
    flags: dict[str, object] = {}

    # ---- header: logo + bank block + IFSC
    _logo(draw, spec.bank, ppm, pr.bank_color, pr.bold_path)
    b1 = _text(draw, (19 * ppm, 9.0 * ppm), spec.bank.name, bold(4.6), pr.bank_color)
    b2 = _text(draw, (19 * ppm, 12.6 * ppm), f"{spec.branch} Branch, {spec.city}, {spec.state}", reg(2.4), ink_print)
    boxes["bank_block"] = union_box(b1, b2)  # type: ignore[assignment]
    _text(draw, (19 * ppm, 16.2 * ppm), "IFSC:", reg(2.4), ink_print)
    lbl_w = draw.textlength("IFSC: ", font=reg(2.4))
    boxes["ifsc"] = _text(draw, (19 * ppm + lbl_w, 16.2 * ppm), spec.ifsc, reg(2.4), ink_print)
    if spec.specimen_mark:
        draw.text((W / 2, 1.8 * ppm), SPECIMEN_TEXT, font=reg(1.6), fill=(150, 150, 150), anchor="mm")

    # ---- validity + date boxes
    draw.text((196 * ppm, 4.8 * ppm), "Valid for three months only", font=reg(1.8), fill=ink_print, anchor="rs")
    for i in range(8):
        x = (DATE_BOX_X0 + i * DATE_BOX_W) * ppm
        draw.rectangle([x, DATE_BOX_Y0 * ppm, x + DATE_BOX_W * ppm, (DATE_BOX_Y0 + DATE_BOX_H) * ppm], outline=ink_print, width=max(1, round(0.2 * ppm)))
        draw.text((x + DATE_BOX_W * ppm / 2, (DATE_BOX_Y0 + DATE_BOX_H + 2.2) * ppm), "DDMMYYYY"[i], font=reg(1.6), fill=(110, 110, 120), anchor="ms")
    date_region: Box = (
        int(DATE_BOX_X0 * ppm), int(DATE_BOX_Y0 * ppm),
        int((DATE_BOX_X0 + 8 * DATE_BOX_W) * ppm) + 1, int((DATE_BOX_Y0 + DATE_BOX_H) * ppm) + 1,
    )

    # ---- Pay / Rupees lines, amount box
    lw = max(1, round(0.18 * ppm))
    _text(draw, (6 * ppm, PAY_BASE * ppm), "Pay", reg(3.0), ink_print)
    draw.line([(PAY_LINE_X0 * ppm, (PAY_BASE + 0.6) * ppm), (PAY_LINE_X1 * ppm, (PAY_BASE + 0.6) * ppm)], fill=ink_print, width=lw)
    bearer_box = _text(draw, (174 * ppm, PAY_BASE * ppm), "or Bearer", reg(2.8), ink_print)
    _text(draw, (6 * ppm, WORDS1_BASE * ppm), "Rupees", reg(3.0), ink_print)
    for x0, base in ((WORDS1_X0 - 1, WORDS1_BASE), (WORDS2_X0 - 1, WORDS2_BASE)):
        draw.line([(x0 * ppm, (base + 0.6) * ppm), (WORDS_X1 * ppm, (base + 0.6) * ppm)], fill=ink_print, width=lw)
    ax1, ay1, ax2, ay2 = (v * ppm for v in AMT_BOX)
    draw.rectangle([ax1, ay1, ax2, ay2], outline=ink_print, width=max(1, round(0.25 * ppm)), fill=(255, 255, 255))
    if pr.rupee_font_path:
        draw.text((ax1 + 1.2 * ppm, (ay1 + ay2) / 2), "₹", font=_font(pr.rupee_font_path, 5.2 * ppm), fill=ink_print, anchor="lm")
        flags["rupee_symbol"] = "glyph"
    else:
        draw.text((ax1 + 1.0 * ppm, (ay1 + ay2) / 2), "Rs.", font=reg(3.0), fill=ink_print, anchor="lm")
        flags["rupee_symbol"] = "text_fallback"

    # ---- account number
    _text(draw, (6 * ppm, ACC_LABEL_BASE * ppm), "A/c No.", reg(2.8), ink_print)
    draw.rectangle([19 * ppm, (ACC_LABEL_BASE - 5) * ppm, 72 * ppm, (ACC_LABEL_BASE + 1.6) * ppm], outline=ink_print, width=lw)
    boxes["account_number"] = _text(draw, (21 * ppm, (ACC_LABEL_BASE - 0.2) * ppm), spec.account_number, bold(3.4), ink_print)
    draw.text((75 * ppm, ACC_LABEL_BASE * ppm), "SB A/c" if spec.account_type == "savings" else "CA A/c", font=reg(2.2), fill=ink_print, anchor="ls")

    # ---- signature area labels
    sx1, sy1, sx2, sy2 = (v * ppm for v in SIGN_AREA)
    holder_text = " / ".join(h.upper() for h in spec.holders)
    draw.text((sx2, 71.2 * ppm), holder_text, font=bold(2.3), fill=ink_print, anchor="rs")
    draw.text((sx2, 74.3 * ppm), "Please sign above", font=reg(1.9), fill=ink_print, anchor="rs")
    draw.text((6 * ppm, 74.3 * ppm), "CTS-2010", font=bold(2.0), fill=ink_print, anchor="ls")

    # ---- MICR line
    if spec.micr_fonts is not None:
        micr_box = draw_micr(img, spec.micr, MICR_X, MICR_BASE, ppm, spec.micr_fonts)
        if micr_box:
            boxes["micr_line"] = micr_box
        flags["micr_font"] = spec.micr_fonts.mode

    words_lines: list[str] = []
    hand = spec.hand
    if hand is not None:
        hp = hand.params
        ink = hand.ink_rgb

        def params(role: str, size_mm: float) -> HandParams:
            return HandParams(
                font_path=hand.fonts[role][1],
                size_px=size_mm * ppm * hp.get("size_factor", 1.0),
                color_rgb=ink,
                slant_deg=hp.get("slant", 0.0),
                slant_char_jitter_deg=hp.get("slant_jitter", 3.0),
                size_jitter=hp.get("size_jitter", 0.08),
                wobble_px=hp.get("wobble", 3.0) * ppm / 7.92,
                wobble_period_px=float(rng.uniform(120, 260)) * ppm / 7.92,
                wobble_phase=float(rng.uniform(0, 6.28)),
                drift_slope=float(rng.normal(0, 0.006)),
                stroke_width=int(hp.get("stroke", 0)),
                tracking=float(rng.uniform(-0.02, 0.05)),
            )

        # payee
        pp = params("payee", 6.2)
        bx = draw_hand_text(img, hand.payee, (PAY_LINE_X0 + 3 + rng.uniform(0, 6)) * ppm, (PAY_BASE - 0.4) * ppm, pp, rng,
                            max_width=(PAY_LINE_X1 - PAY_LINE_X0 - 12) * ppm)
        if bx:
            boxes["payee"] = bx
        # amount in words (1–2 lines)
        wp = params("words", 5.6)
        widths = [(WORDS_X1 - WORDS1_X0 - 3) * ppm, (WORDS_X1 - WORDS2_X0 - 3) * ppm]
        words_lines, scale = fit_lines(hand.words.split(), widths, wp, hand.words_force_break)
        wp = wp.model_copy(update={"size_px": wp.size_px * scale})
        wbox: Box | None = None
        for i, line in enumerate(words_lines[:2]):
            x0 = (WORDS1_X0 + 1 + rng.uniform(0, 3)) if i == 0 else (WORDS2_X0 + 1 + rng.uniform(0, 3))
            wbox = union_box(wbox, draw_hand_text(img, line, x0 * ppm, ((WORDS1_BASE if i == 0 else WORDS2_BASE) - 0.4) * ppm, wp, rng, max_width=widths[i]))
        if wbox:
            boxes["amount_words"] = wbox
        # amount in figures
        fp = params("figures", 5.8)
        fbox = draw_hand_text(img, hand.figures, ax1 + 7.5 * ppm + rng.uniform(0, 2) * ppm, ay2 - 2.3 * ppm, fp, rng, max_width=ax2 - ax1 - 9 * ppm)
        if fbox:
            boxes["amount_figures"] = fbox
        # date digits, one per box
        dp = params("date", 5.0).model_copy(update={"wobble_px": 0.5})
        digits = hand.date.strftime("%d%m%Y")
        dbox: Box | None = date_region
        for i, d in enumerate(digits):
            cx = (DATE_BOX_X0 + i * DATE_BOX_W + DATE_BOX_W / 2) * ppm
            adv = draw.textlength(d, font=load_font(dp.font_path, round(dp.size_px)))
            dbox = union_box(dbox, draw_hand_text(img, d, cx - adv / 2 + rng.normal(0, 0.4) * ppm,
                                                  (DATE_BOX_Y0 + DATE_BOX_H - 1.3 + rng.normal(0, 0.3)) * ppm, dp, rng))
        boxes["date"] = dbox  # type: ignore[assignment]
        # signature
        sig_box = (int(sx1 + rng.uniform(0, 6) * ppm), int(sy1 + rng.uniform(0, 3) * ppm), int(sx2 - rng.uniform(0, 4) * ppm), int(sy2))
        sbox = draw_signature(img, sig_box, hand.signature, ink, rng)
        if sbox:
            boxes["signature"] = sbox
        # strike-out "or Bearer"
        if hand.strike_bearer:
            yb = (bearer_box[1] + bearer_box[3]) / 2 + rng.normal(0, 1.5)
            draw.line([(bearer_box[0] - 4, yb + rng.normal(0, 2)), (bearer_box[2] + 4, yb + rng.normal(0, 2))], fill=ink, width=max(2, round(0.35 * ppm)))
        # crossing lines (account payee)
        if hand.crossing:
            x0 = rng.uniform(2, 10) * ppm
            ang = math.radians(rng.uniform(50, 65))
            length = rng.uniform(14, 18) * ppm
            gap = rng.uniform(4.5, 6.5) * ppm
            ybot = rng.uniform(20, 26) * ppm
            for off in (0.0, gap):
                p0 = (x0 + off, ybot)
                p1 = (x0 + off + length * math.cos(ang), ybot - length * math.sin(ang))
                draw.line([p0, p1], fill=ink, width=max(2, round(0.3 * ppm)))
            if hand.crossing_text:
                tf = load_font(hand.fonts["crossing"][1], round(2.6 * ppm))
                tw = int(draw.textlength(hand.crossing_text, font=tf)) + 8
                tmp = Image.new("L", (tw, int(3.6 * ppm) + 8), 0)
                ImageDraw.Draw(tmp).text((4, 4), hand.crossing_text, font=tf, fill=255)
                tmp = tmp.rotate(math.degrees(ang), expand=True, resample=Image.Resampling.BICUBIC)
                cxm = x0 + gap / 2 + length * math.cos(ang) / 2
                cym = ybot - length * math.sin(ang) / 2
                img.paste(ink, (int(cxm - tmp.width / 2), int(cym - tmp.height / 2)), tmp)
        flags.update(strike_bearer=hand.strike_bearer, crossing=hand.crossing, crossing_text=hand.crossing_text)

    return RenderResult(image=img, boxes={k: v for k, v in boxes.items() if v}, words_lines=words_lines, flags=flags)
