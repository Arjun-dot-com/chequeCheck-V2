"""Render BLANK cheque templates (printed parts + MICR, no handwriting) for the printout set.

    python -m synth.blank_templates --config config/synth.yaml --n 30

Outputs (all under data/printout/, gitignored):
    templates/tpl_XX.png       300 DPI template images
    blank_cheques.pdf          2 cheques per A4 *landscape* page at ACTUAL SIZE (202 x 92 mm)
    templates.json             printed ground truth per template
    labels.csv                 fill-in sheet: printed columns pre-filled, handwritten columns blank

Print the PDF at 100% / "Actual size" (not "Fit to page"). Landscape A4 is used
because a 202 mm leaf leaves only 4 mm side margins on portrait A4.
The templates carry a "SYNTHETIC SPECIMEN" mark and fictional banks — they are
not negotiable instruments.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .generate import SPLIT_INDEX, font_pools, load_config, plan_accounts, resolve_assets
from .micr import MicrFields
from .names import FICTIONAL_BANKS
from .render import H_MM, W_MM, ChequeSpec, render_cheque

PRINT_PPM = 300 / 25.4  # 300 DPI
MM_TO_PT = 72 / 25.4

CSV_COLUMNS: list[str] = [
    "template_id", "photo_file", "bank_name", "ifsc", "account_number", "cheque_number", "micr_code",
    "micr_line", "payee", "amount_words", "amount_figures", "amount_paise", "date_ddmmyyyy",
    "signatory_name", "writer_id", "notes",
]
HANDWRITTEN_COLUMNS: tuple[str, ...] = (
    "payee", "amount_words", "amount_figures", "amount_paise", "date_ddmmyyyy", "signatory_name", "writer_id", "notes",
)


def build_templates(cfg: dict, n: int) -> list[tuple[ChequeSpec, dict]]:
    assets = resolve_assets(cfg)
    pool = font_pools(cfg, assets)["train"]
    accounts = plan_accounts(cfg, assets, "printout", n, pool)
    rng = np.random.default_rng(np.random.SeedSequence([int(cfg["seed"]), SPLIT_INDEX["printout"], 9]))
    out: list[tuple[ChequeSpec, dict]] = []
    for i in range(n):
        acc = accounts[i % len(accounts)]
        rec = acc.record
        number = f"{int(rec.cheque_book_start) + i // len(accounts):06d}"
        micr = MicrFields(cheque_number=number, micr_code=rec.micr_code, account_short=rec.account_number[-6:],
                          txn_code=str(rng.choice(cfg["micr"]["txn_codes"])))
        spec = ChequeSpec(
            bank=FICTIONAL_BANKS[acc.bank_index], branch=acc.branch_area, city=acc.city, state=acc.state,
            ifsc=rec.ifsc, account_number=rec.account_number, account_type=rec.account_type, holders=rec.holders,
            micr=micr, micr_fonts=assets.micr, printed=acc.printed, pantograph_seed=acc.pantograph_seed,
            specimen_mark=True, hand=None,
        )
        meta = {
            "template_id": f"tpl_{i:02d}", "bank_name": spec.bank.name, "ifsc": rec.ifsc,
            "account_number": rec.account_number, "cheque_number": number, "micr_code": rec.micr_code,
            "micr_line": micr.text(), "holders": rec.holders, "micr_font": assets.micr.mode,
            "bank_block": f"{spec.bank.name}\n{acc.branch_area} Branch, {acc.city}, {acc.state}",
            "printed_font": acc.printed.family, "config_version": cfg["version"],
        }
        out.append((spec, meta))
    return out


def write_pdf(images: list[Path], pdf_path: Path) -> None:
    import pymupdf  # PyMuPDF (already a V1 dependency)

    doc = pymupdf.open()
    page_w, page_h = 297 * MM_TO_PT, 210 * MM_TO_PT  # A4 landscape
    w, h = W_MM * MM_TO_PT, H_MM * MM_TO_PT
    gap = 8 * MM_TO_PT
    top = (page_h - 2 * h - gap) / 2
    left = (page_w - w) / 2
    for k in range(0, len(images), 2):
        page = doc.new_page(width=page_w, height=page_h)
        for j, img in enumerate(images[k:k + 2]):
            y = top + j * (h + gap)
            rect = pymupdf.Rect(left, y, left + w, y + h)
            buf = io.BytesIO()
            Image.open(img).convert("RGB").save(buf, format="JPEG", quality=90, dpi=(300, 300))
            page.insert_image(rect, stream=buf.getvalue())
            page.draw_rect(rect, color=(0.6, 0.6, 0.6), width=0.3)  # cut line
        page.insert_text((left, page_h - 4 * MM_TO_PT), "Print at 100% / Actual size. Cut along the grey lines. "
                         "SYNTHETIC SPECIMENS - fictional banks - not negotiable.", fontsize=7, color=(0.4, 0.4, 0.4))
    doc.save(str(pdf_path))
    doc.close()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/synth.yaml")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--out", default="data/printout")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    out = Path(args.out)
    (out / "templates").mkdir(parents=True, exist_ok=True)
    templates = build_templates(cfg, args.n)
    paths: list[Path] = []
    metas: list[dict] = []
    for i, (spec, meta) in enumerate(templates):
        res = render_cheque(spec, PRINT_PPM, np.random.default_rng(i))
        p = out / "templates" / f"{meta['template_id']}.png"
        res.image.save(p, dpi=(300, 300))
        paths.append(p)
        metas.append(meta)
    write_pdf(paths, out / "blank_cheques.pdf")
    (out / "templates.json").write_text(json.dumps(metas, indent=1, ensure_ascii=False), encoding="utf-8")
    csv_path = out / "labels.csv"
    if csv_path.exists():
        csv_path = out / "labels.template.csv"  # never overwrite a sheet you may have filled in
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        wr.writeheader()
        for m in metas:
            wr.writerow({c: m.get(c, "") for c in CSV_COLUMNS} | {"photo_file": f"{m['template_id']}.jpg"})
    print(f"templates: {len(paths)} -> {out / 'blank_cheques.pdf'}; fill-in sheet: {csv_path}")


if __name__ == "__main__":
    main()
