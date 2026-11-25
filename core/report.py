"""PDF report for one cheque (reportlab). Account numbers are masked except the last 4 digits."""

from __future__ import annotations

import io
import re
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NOT_VERIFIED = (
    "This report does NOT verify: magnetic MICR ink (the MICR line is an optical read only); "
    "UV features, watermarks or paper security features; it is NOT a legal or forensic fraud determination; "
    "risk bands are NOT calibrated. Field confidences are model scores with thresholds calibrated on "
    "synthetic data only unless stated; signature similarity thresholds come from a public dataset."
)
STATE_COLOURS = {"confident": (22, 163, 74), "uncertain": (217, 119, 6), "not_detected": (220, 38, 38),
                 "unsupported": (107, 114, 128)}


def mask_account(text: str) -> str:
    return re.sub(r"\d{5,}(?=\d{4}\b)", lambda m: "X" * len(m.group(0)), text)


def _fmt_value(field: str, v: object) -> str:
    if v is None:
        return "-"
    if field in ("amount_words", "amount_figures") and isinstance(v, int):
        r, p = divmod(v, 100)
        return f"Rs {r:,}.{p:02d} ({v} paise)"
    if isinstance(v, dict):
        if field == "micr_line":
            v = {k: v.get(k) for k in ("cheque_number", "micr_code", "account_short", "txn_code") if v.get(k)}
            if v.get("account_short"):
                v["account_short"] = "XX" + str(v["account_short"])[-4:]
        return ", ".join(f"{k}={val}" for k, val in v.items())
    return mask_account(str(v)) if field in ("account_number",) else str(v)


def annotated_image(path: str, fields: dict, max_w: int = 1400) -> bytes:
    img = Image.open(path).convert("RGB")
    draw = ImageDraw.Draw(img)
    w = max(2, img.width // 500)
    for name, f in fields.items():
        if f.get("box"):
            x1, y1, x2, y2 = f["box"]
            col = STATE_COLOURS.get(f["state"], (0, 0, 0))
            draw.rectangle([x1, y1, x2, y2], outline=col, width=w)
            draw.text((x1 + 2, max(0, y1 - 12)), name, fill=col)
    if img.width > max_w:
        img = img.resize((max_w, int(img.height * max_w / img.width)))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def build_report(result: dict, image_path: str, review_history: list[dict], audit_ok: tuple[bool, str]) -> bytes:
    ss = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=ss["BodyText"], fontSize=7.5, leading=9)
    buf = io.BytesIO()

    def footer(canvas, doc) -> None:  # noqa: ANN001
        canvas.saveState()
        canvas.setFont("Helvetica", 6.5)
        text = canvas.beginText(15 * mm, 14 * mm)
        line = ""
        for word in NOT_VERIFIED.split():
            if len(line) + len(word) > 150:
                text.textLine(line)
                line = ""
            line += word + " "
        text.textLine(line)
        canvas.drawText(text)
        canvas.drawRightString(A4[0] - 15 * mm, 8 * mm, f"cheque {result['id']} — page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=24 * mm,
                            title=f"ChequeCheck report {result['id']}")
    story: list = []
    d = result.get("decision") or {}
    rv = result.get("review") or {}
    story.append(Paragraph("ChequeCheck V2 — cheque processing report", ss["Title"]))
    meta = [["Cheque id", result["id"]], ["Mode", result["mode"]], ["Received", result["created_at"]],
            ["Input image sha256", result["image"]["sha256"]], ["Image size", f"{result['image']['width']} x {result['image']['height']} px"],
            ["System decision", f"{d.get('outcome')} (step {d.get('step')}, deciding rule {d.get('deciding_rule')})"],
            ["Human final outcome", f"{rv.get('final_outcome') or 'none yet'}" + (f" by {rv.get('final_by')} at {rv.get('final_at')}" if rv.get("final_by") else "")],
            ["Risk band", f"{(result.get('risk') or {}).get('band')} (uncalibrated)"],
            ["Audit chain", ("verified" if audit_ok[0] else "BROKEN") + f" — {audit_ok[1]}"]]
    t = Table([[Paragraph(f"<b>{a}</b>", small), Paragraph(str(b), small)] for a, b in meta], colWidths=[40 * mm, 140 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t, Spacer(1, 4 * mm)]
    if Path(image_path).is_file():
        img = annotated_image(image_path, result["fields"])
        pil = Image.open(io.BytesIO(img))
        width = 180 * mm
        story += [RLImage(io.BytesIO(img), width=width, height=width * pil.height / pil.width), Spacer(1, 2 * mm),
                  Paragraph("Box colours: green = confident, amber = uncertain, red = not detected, grey = unsupported.", small),
                  Spacer(1, 4 * mm)]
    if d.get("reasons"):
        story += [Paragraph("<b>Decision reasons</b>", ss["Heading3"])] + [Paragraph(f"• {r}", small) for r in d["reasons"][:12]]
        if d.get("return_reasons"):
            story.append(Paragraph("Return reasons: " + "; ".join(d["return_reasons"]), small))
        if d.get("release_date"):
            story.append(Paragraph(f"Release date: {d['release_date']}", small))
    story += [Paragraph("<b>Extracted fields</b>", ss["Heading3"])]
    rows = [["Field", "Value", "State", "Confidence", "Calibration"]]
    for name, f in result["fields"].items():
        conf = "-" if f.get("confidence") is None else f"{f['confidence']:.3f}"
        rows.append([name, Paragraph(_fmt_value(name, f.get("value")), small), f["state"], conf, f.get("calibration") or "-"])
    ft = Table(rows, colWidths=[30 * mm, 80 * mm, 22 * mm, 20 * mm, 28 * mm], repeatRows=1)
    ft.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                            ("FONTSIZE", (0, 0), (-1, -1), 7.5)]))
    story += [ft, Spacer(1, 4 * mm), Paragraph("<b>Checks</b>", ss["Heading3"])]
    crow = [["Rule", "Outcome", "Requirement", "Reason"]]
    for c in result["checks"]:
        crow.append([c["rule_id"] + (" (hard)" if c.get("hard") else ""), c["outcome"].replace("_", " "), c["requirement"],
                     Paragraph(mask_account(c["reason"]), small)])
    ct = Table(crow, colWidths=[22 * mm, 26 * mm, 20 * mm, 112 * mm], repeatRows=1)
    ct.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                            ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [ct, Spacer(1, 4 * mm), Paragraph("<b>Review history</b>", ss["Heading3"])]
    if not review_history:
        story.append(Paragraph("No human review.", small))
    for h in review_history:
        p = h.get("payload") or {}
        corr = p.get("corrections") or {}
        corr_txt = "; ".join(f"{k} -> {mask_account(str(v['value'])) if k == 'account_number' else v['value']} ({v['reason']})" for k, v in corr.items())
        story.append(Paragraph(f"{h['at']} — <b>{h['by']}</b> {h['action'].replace('_', ' ')}"
                               + (f" → proposed {p.get('proposed_outcome')}" if p.get("proposed_outcome") and h["action"] == "propose" else "")
                               + f": {h['notes']}" + (f"<br/>corrections: {corr_txt}" if corr_txt else ""), small))
    story += [Spacer(1, 4 * mm), Paragraph("<b>Versions</b>", ss["Heading3"])]
    for k, v in (d.get("versions") or {}).items():
        story.append(Paragraph(f"{k}: {v}", small))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
