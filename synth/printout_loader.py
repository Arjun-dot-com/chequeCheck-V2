"""Load hand-filled printout photos + labels.csv into the shared gt.jsonl schema (group=printout).

    python -m synth.printout_loader --csv data/printout/labels.csv --photos data/printout/photos \
        --out data/printout/gt.jsonl

Boxes are not required for this set (empty ``boxes``). Rows without a photo
file, or with invalid values, are skipped and reported — never silently fixed.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import logging
import os
from pathlib import Path

import cv2
import numpy as np
from pydantic import BaseModel

from .names import IFSC_RE
from .numwords import parse_figures_paise
from .schema import ChequeGT, FieldGT

LOGGER = logging.getLogger(__name__)


class LoadReport(BaseModel):
    loaded: int
    skipped: list[str]


def _image_size(path: Path) -> tuple[int, int] | None:
    data = np.fromfile(str(path), dtype=np.uint8)  # handles non-ASCII Windows paths
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return None
    return img.shape[1], img.shape[0]


def row_to_gt(row: dict[str, str], photos_dir: Path, out_dir: Path) -> ChequeGT:
    """Convert one CSV row; raises ValueError with a reason if the row is unusable."""
    tid = (row.get("template_id") or "").strip()
    photo = (row.get("photo_file") or "").strip()
    if not tid or not photo:
        raise ValueError("template_id and photo_file are required")
    img_path = photos_dir / photo
    if not img_path.is_file():
        raise ValueError(f"photo not found: {img_path}")
    size = _image_size(img_path)
    if size is None:
        raise ValueError(f"photo not decodable: {img_path}")

    def val(k: str) -> str | None:
        v = (row.get(k) or "").strip()
        return v or None

    figures = val("amount_figures")
    paise_txt = val("amount_paise")
    if paise_txt is not None:
        if not paise_txt.isdigit():
            raise ValueError(f"amount_paise must be integer paise, got {paise_txt!r}")
        amount_paise: int | None = int(paise_txt)
        parsed = parse_figures_paise(figures)
        if parsed is not None and parsed != amount_paise:
            raise ValueError(f"amount_paise {amount_paise} disagrees with amount_figures {figures!r} ({parsed})")
    else:
        amount_paise = parse_figures_paise(figures)
        if figures and amount_paise is None:
            raise ValueError(f"cannot parse amount_figures {figures!r}; fill amount_paise explicitly")

    date_txt = val("date_ddmmyyyy")
    date_iso = None
    date_flag = None
    if date_txt is not None:
        digits = "".join(ch for ch in date_txt if ch.isdigit())
        if len(digits) != 8:
            raise ValueError(f"bad date_ddmmyyyy {date_txt!r}: need 8 digits DDMMYYYY")
        try:
            date_iso = dt.datetime.strptime(digits, "%d%m%Y").date().isoformat()
        except ValueError:
            # the writer wrote an impossible calendar date (e.g. 31/04): keep the written digits as the text GT,
            # but there is NO valid ISO date to score against (date_iso stays None and is excluded from scoring)
            date_flag = f"invalid_calendar_date:{digits}"
            LOGGER.warning("row %s: date %s is not a valid calendar date - kept as text only", tid, digits)
        date_txt = digits

    ifsc = val("ifsc")
    if ifsc and not IFSC_RE.match(ifsc):
        raise ValueError(f"bad IFSC {ifsc!r}")

    fields: dict[str, FieldGT] = {
        "bank_block": FieldGT(text=val("bank_name"), normalised={"bank_name": val("bank_name")}),
        "ifsc": FieldGT(text=ifsc, normalised={"ifsc": ifsc}),
        "account_number": FieldGT(text=val("account_number"), normalised={"account_number": val("account_number")}),
        "micr_line": FieldGT(text=val("micr_line"), normalised={"cheque_number": val("cheque_number"), "micr_code": val("micr_code")}),
        "signature": FieldGT(text=None, handwritten=True, normalised={"signatory_name": val("signatory_name")}),
    }
    if val("payee"):
        fields["payee"] = FieldGT(text=val("payee"), handwritten=True, normalised={"payee": " ".join((val("payee") or "").split()).upper()})
    if val("amount_words"):
        fields["amount_words"] = FieldGT(text=val("amount_words"), handwritten=True, normalised={"amount_paise": amount_paise})
    if figures:
        fields["amount_figures"] = FieldGT(text=figures, handwritten=True, normalised={"amount_paise": amount_paise})
    if date_txt:
        fields["date"] = FieldGT(text=date_txt, handwritten=True, normalised={"date_iso": date_iso})

    return ChequeGT(
        image_id=f"printout_{tid}_{Path(photo).stem}",
        image_path=os.path.relpath(img_path, out_dir).replace("\\", "/"),
        group="printout", split="printout", image_width=size[0], image_height=size[1],
        fields=fields, boxes={}, flags={"writer_id": val("writer_id"), "notes": val("notes"), "date_flag": date_flag},
        generator={"source": "printout_loader", "template_id": tid},
    )


def load_printout(csv_path: Path, photos_dir: Path, out_path: Path) -> LoadReport:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    skipped: list[str] = []
    records: list[ChequeGT] = []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for i, row in enumerate(csv.DictReader(fh), start=2):
            try:
                records.append(row_to_gt(row, photos_dir, out_path.parent))
            except ValueError as exc:
                skipped.append(f"line {i}: {exc}")
                LOGGER.warning("skipped CSV line %d: %s", i, exc)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r.model_dump(mode="json"), ensure_ascii=False, sort_keys=True) + "\n")
    return LoadReport(loaded=len(records), skipped=skipped)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", default="data/printout/labels.csv")
    ap.add_argument("--photos", default="data/printout/photos")
    ap.add_argument("--out", default="data/printout/gt.jsonl")
    args = ap.parse_args(argv)
    rep = load_printout(Path(args.csv), Path(args.photos), Path(args.out))
    print(rep.model_dump_json(indent=1))


if __name__ == "__main__":
    main()
