"""Field-level OCR experiment harness on the printout set (data/printout/labels.csv).

    python -m eval.ocr_fields --split dev   [--out reports/ocr_sprint/fields_dev.json]
    python -m eval.ocr_fields --split test
    python -m eval.ocr_fields --split all --pipeline     # full ChequeExtractor (production path) only

Splits are by WRITER so tuning on one hand is checked on another (anti-memorisation):
    dev  = writer_id 1      test = writer_id 2
Decisions about which variant to use must be taken on ``dev`` only; ``test`` is run once to confirm.

Labels are ground truth for SCORING ONLY - nothing in this file feeds a label back into a reading.
Rows without an image are skipped and listed explicitly; nothing is fabricated for them.

Metrics per field and variant: exact match of the normalised value (paise / ISO date / upper-cased text),
CER and WER of the raw transcription, empty/unparsed counts, and "hit@k" = the correct value is among the
top-k candidates (headroom indicator, not accuracy).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import time
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]
LABELS = REPO / "data" / "printout" / "labels.csv"
PHOTOS = REPO / "data" / "printout" / "photos"
SPLITS = {"dev": {"1"}, "test": {"2"}, "all": {"1", "2"}}


# ------------------------------------------------------------------ ground truth
def load_rows(split: str) -> tuple[list[dict], list[dict]]:
    rows, missing = [], []
    for r in csv.DictReader(open(LABELS, encoding="utf-8")):
        if not r["photo_file"]:
            missing.append({"template_id": r["template_id"], "reason": "no photo_file in labels.csv"})
            continue
        if not (PHOTOS / r["photo_file"]).is_file():
            missing.append({"template_id": r["template_id"], "reason": f"{r['photo_file']} not found"})
            continue
        if r["writer_id"].strip() in SPLITS[split]:
            rows.append(r)
    return rows, missing


def gt_date_iso(ddmmyyyy: str) -> str | None:
    """ISO date, or None when the WRITTEN date is not a valid calendar date (e.g. 31/04)."""
    s = ddmmyyyy.strip()
    try:
        return dt.date(int(s[4:]), int(s[2:4]), int(s[:2])).isoformat()
    except ValueError:
        return None


def norm_text(s: str | None) -> str:
    return " ".join((s or "").upper().replace(".", ". ").split()).replace(" .", ".")


def cer(pred: str, gt: str) -> float:
    from rapidfuzz.distance import Levenshtein

    return Levenshtein.distance(pred, gt) / max(1, len(gt))


def wer(pred: str, gt: str) -> float:
    from rapidfuzz.distance import Levenshtein

    return Levenshtein.distance(pred.split(), gt.split()) / max(1, len(gt.split()))


# ------------------------------------------------------------------ crop variants (generic, label-free)
def clean_crop(crop: np.ndarray, pad: int = 6) -> np.ndarray:
    """Same clean-up the pipeline uses (cv_core/readers/pen.py)."""
    from cv_core.readers.pen import remove_rules_and_tighten

    return remove_rules_and_tighten(crop, pad)


# ------------------------------------------------------------------ experiment
def run(split: str, out: Path | None, pipeline: bool, fields: set[str] | None = None, only_seg: bool = False) -> dict:
    from cv_core.extraction import ChequeExtractor
    from cv_core.geometry import prepare_image
    from cv_core.readers.amount_figures import parse_amount_figures
    from cv_core.readers.amount_words import parse_amount_words
    from cv_core.readers.date import parse_date_text, remove_box_lines
    from cv_core.readers.htr import combine_lines, split_lines
    from cv_core.readers.payee import normalise_payee

    rows, missing = load_rows(split)
    ex = ChequeExtractor(store_dir=None)
    res: dict[str, dict[str, list[dict]]] = {}

    def record(field: str, variant: str, gt_value, gt_text: str, cands, parse) -> None:  # noqa: ANN001
        parsed = [parse(c.text) for c in cands]
        top = cands[0].text if cands else ""
        best_valid = next(((c.text, p) for c, p in zip(cands, parsed) if p is not None), (top, None))
        res.setdefault(field, {}).setdefault(variant, []).append({
            "gt": gt_value, "top1_text": top, "chosen_text": best_valid[0], "chosen": best_valid[1],
            "exact": best_valid[1] is not None and best_valid[1] == gt_value,
            "hit_k": any(p is not None and p == gt_value for p in parsed),
            "cer": cer(norm_text(best_valid[0]), norm_text(gt_text)), "wer": wer(norm_text(best_valid[0]), norm_text(gt_text)),
            "empty": not top.strip(), "unparsed": best_valid[1] is None,
            "cands": [[c.text, c.score, p] for c, p in zip(cands, parsed)]})

    figs = lambda t: parse_amount_figures(t).amount_paise  # noqa: E731
    words = lambda t: parse_amount_words(t).amount_paise  # noqa: E731
    date = lambda t: parse_date_text(t, 2000, 2099)[0]  # noqa: E731
    payee = lambda t: normalise_payee(t) or None  # noqa: E731
    timings = []
    for i, r in enumerate(rows, 1):
        img = cv2.imread(str(PHOTOS / r["photo_file"]))
        t0 = time.perf_counter()
        gp, gw, gd = int(r["amount_paise"]), int(r["amount_paise"]), gt_date_iso(r["date_ddmmyyyy"])
        gpay = normalise_payee(r["payee"])
        if pipeline:
            fr = ex.extract(img, date_window=False).fields
            for f, gv, gt_text in (("amount_figures", gp, r["amount_figures"]), ("amount_words", gw, r["amount_words"]),
                                   ("date", gd, r["date_ddmmyyyy"]), ("payee", gpay, r["payee"])):
                x = fr[f]
                res.setdefault(f, {}).setdefault("pipeline", []).append({
                    "gt": gv, "top1_text": x.raw_text or "", "chosen_text": x.raw_text or "", "chosen": x.value_normalised,
                    "exact": x.value_normalised is not None and x.value_normalised == gv, "state": x.state,
                    "silent": x.state == "confident" and x.value_normalised != gv,
                    "hit_k": any(c.parsed == gv for c in x.candidates if c.parsed is not None),
                    "cer": cer(norm_text(x.raw_text), norm_text(gt_text)), "wer": wer(norm_text(x.raw_text), norm_text(gt_text)),
                    "empty": not (x.raw_text or "").strip(), "unparsed": x.value_normalised is None})
            timings.append(time.perf_counter() - t0)
            print(f"{i}/{len(rows)} {r['photo_file']} {time.perf_counter() - t0:.1f}s", flush=True)
            continue
        prepared = prepare_image(img, deskew=True)
        dets = ex.detector.detect(prepared)
        htr = ex.htr
        for f, kind, parse, gv, gt_text in (("amount_figures", "figures", figs, gp, r["amount_figures"]),
                                            ("payee", None, payee, gpay, r["payee"])):
            if f not in dets or (fields and f not in fields):
                continue
            crop = dets[f].crop
            if f == "amount_figures" and ex.digits is not None:
                from cv_core.readers.figures_seg import read_figures_by_segmentation

                from cv_core.readers.figures_seg import digits_only_image

                record(f, "seg/digit_cnn", gv, gt_text, read_figures_by_segmentation(crop, ex.digits), parse)
                dimg, _ = digits_only_image(crop)
                if dimg is not None:
                    record(f, "seg-erase/free", gv, gt_text, htr.recognize_batch([dimg])[0], parse)
                    record(f, "seg-erase/constrained", gv, gt_text, htr.recognize_batch([dimg], constraint="figures")[0], parse)
                if only_seg:
                    continue
            if f == "payee":
                from cv_core.readers.pen import pen_only

                pc = pen_only(crop)[0]
                record(f, "pen/free", gv, gt_text, htr.recognize_batch([pc])[0], parse)
                record(f, "pen/name", gv, gt_text, htr.recognize_batch([pc], constraint="name")[0], parse)
                record(f, "raw/name", gv, gt_text, htr.recognize_batch([crop], constraint="name")[0], parse)
                record(f, "clean/name", gv, gt_text, htr.recognize_batch([clean_crop(crop)], constraint="name")[0], parse)
                record(f, "pen-clean/name", gv, gt_text, htr.recognize_batch([clean_crop(pc)], constraint="name")[0], parse)
            for vname, c in (("raw", crop), ("clean", clean_crop(crop))):
                record(f, f"{vname}/free", gv, gt_text, htr.recognize_batch([c])[0], parse)
                if kind:
                    record(f, f"{vname}/constrained", gv, gt_text, htr.recognize_batch([c], constraint=kind)[0], parse)
        if "amount_words" in dets and (not fields or "amount_words" in fields):
            crop = dets["amount_words"].crop
            from cv_core.readers.htr import line_images

            from cv_core.readers.pen import pen_only

            bands = split_lines(crop, valley=True)
            imgs, _how = line_images(crop, bands)
            pcrop, _ = pen_only(crop)
            pimgs, _ = line_images(pcrop, split_lines(pcrop, valley=True))
            from cv_core.readers.htr import join_lines

            for vname, ls_ in (("raw", imgs), ("pen", pimgs), ("clean", [clean_crop(x) for x in imgs])):
                j = join_lines(ls_)
                record("amount_words", f"joined-{vname}/free", gw, r["amount_words"], htr.recognize_batch([j])[0], words)
                record("amount_words", f"joined-{vname}/grammar", gw, r["amount_words"],
                       htr.recognize_batch([j], constraint="amount")[0], words)
            for vname in ("raw", "clean", "pen"):
                lines = imgs if vname == "raw" else [clean_crop(x) for x in imgs] if vname == "clean" else pimgs
                for mode in ("free", "constrained"):
                    per = htr.recognize_batch(lines, constraint="words" if mode == "constrained" else None)
                    record("amount_words", f"{vname}/{mode}", gw, r["amount_words"], combine_lines(per), words)
        if "date" in dets and (not fields or "date" in fields):
            crop = remove_box_lines(dets["date"].crop)
            record("date", "line/free", gd, r["date_ddmmyyyy"], htr.recognize_batch([crop])[0], date)
            record("date", "line/constrained", gd, r["date_ddmmyyyy"], htr.recognize_batch([crop], constraint="digits")[0], date)
            from cv_core.readers.pen import pen_only

            pdc = remove_box_lines(pen_only(dets["date"].crop)[0])
            record("date", "pen-line/constrained", gd, r["date_ddmmyyyy"], htr.recognize_batch([pdc], constraint="digits")[0], date)
        timings.append(time.perf_counter() - t0)
        print(f"{i}/{len(rows)} {r['photo_file']} {time.perf_counter() - t0:.1f}s", flush=True)

    summary = {"split": split, "writers": sorted(SPLITS[split]), "n_images": len(rows), "missing": missing,
               "sec_per_cheque": round(float(np.mean(timings)), 2) if timings else None, "fields": {}}
    for f, variants in res.items():
        summary["fields"][f] = {}
        for v, items in variants.items():
            n = len(items)
            summary["fields"][f][v] = {
                "n": n, "exact": round(sum(x["exact"] for x in items) / n, 3), "hit@k": round(sum(x["hit_k"] for x in items) / n, 3),
                "cer": round(float(np.mean([x["cer"] for x in items])), 3), "wer": round(float(np.mean([x["wer"] for x in items])), 3),
                "empty": sum(x["empty"] for x in items), "unparsed": sum(x["unparsed"] for x in items),
                **({"confident": sum(x.get("state") == "confident" for x in items), "silent_errors": sum(x.get("silent", False) for x in items)}
                   if "state" in items[0] else {})}
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"summary": summary, "items": res}, indent=1, default=str), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=list(SPLITS), default="dev")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--pipeline", action="store_true", help="evaluate the production ChequeExtractor output only")
    ap.add_argument("--fields", nargs="*", help="restrict experiment to these fields")
    ap.add_argument("--only-seg", action="store_true", help="figures: segmentation variant only")
    a = ap.parse_args()
    s = run(a.split, a.out, a.pipeline, set(a.fields or []) or None, a.only_seg)
    print(f"\nsplit={s['split']} writers={s['writers']} images={s['n_images']} missing={len(s['missing'])} "
          f"sec/cheque={s['sec_per_cheque']}")
    for m in s["missing"]:
        print(f"  missing: {m['template_id']}: {m['reason']}")
    print(f"{'field':16}{'variant':22}{'n':>4}{'exact':>8}{'hit@k':>8}{'CER':>8}{'WER':>8}{'unparsed':>10}{'conf':>6}{'silent':>7}")
    for f, vs in s["fields"].items():
        for v, m in vs.items():
            print(f"{f:16}{v:22}{m['n']:>4}{m['exact']:>8.3f}{m['hit@k']:>8.3f}{m['cer']:>8.3f}{m['wer']:>8.3f}{m['unparsed']:>10}"
                  f"{m.get('confident', ''):>6}{m.get('silent_errors', ''):>7}")


if __name__ == "__main__":
    main()
