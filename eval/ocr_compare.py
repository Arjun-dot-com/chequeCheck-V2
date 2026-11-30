"""Before/after comparison of two printout_eval runs, split by writer (dev = writer 1, test = writer 2).

    python -m eval.ocr_compare reports/ocr_sprint/baseline reports/ocr_sprint/after [--md out.md]

Per field: exact match of the normalised value, CER of the raw text (text fields), share marked confident and
SILENT errors (confident but wrong). Amounts: both readings right, readings agree, agree-but-wrong.
Labels are only used for scoring here.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from rapidfuzz.distance import Levenshtein

from .ocr_fields import LABELS, gt_date_iso, norm_text

FIELDS = {  # field -> (normalised key, gt getter)
    "amount_words": ("amount_paise", lambda g: int(g["amount_paise"])),
    "amount_figures": ("amount_paise", lambda g: int(g["amount_paise"])),
    "date": ("date_iso", lambda g: gt_date_iso(g["date_ddmmyyyy"])),
    "payee": ("payee", lambda g: norm_text(g["payee"])),
    "ifsc": ("ifsc", lambda g: g["ifsc"].strip().upper()),
    "account_number": ("account_number", lambda g: g["account_number"].strip()),
}
TEXT_GT = {"payee": "payee", "amount_words": "amount_words", "bank_block": "bank_name"}


def load(run: Path) -> dict[str, dict]:
    out = {}
    for line in open(run / "preds.jsonl", encoding="utf-8"):
        r = json.loads(line)
        page = r["image_id"].split("_page_")[-1]
        out[f"page_{page}.jpg"] = r["fields"]
    return out


def score(preds: dict[str, dict], rows: list[dict]) -> dict:
    res: dict[str, dict] = {}
    for f, (key, gt_of) in FIELDS.items():
        n = exact = conf = silent = 0
        cers = []
        for g in rows:
            p = preds.get(g["photo_file"], {}).get(f)
            if p is None:
                continue
            gt = gt_of(g)
            v = (p.get("normalised") or {}).get(key)
            if f == "payee" and v is not None:
                v = norm_text(v)
            n += 1
            ok = v is not None and v == gt
            exact += ok
            conf += p["state"] == "confident"
            silent += p["state"] == "confident" and not ok
            if f in TEXT_GT:
                cers.append(Levenshtein.distance(norm_text(p.get("value")), norm_text(g[TEXT_GT[f]])) / max(1, len(norm_text(g[TEXT_GT[f]]))))
        res[f] = {"n": n, "exact": exact, "confident": conf, "silent": silent,
                  "cer": round(sum(cers) / len(cers), 3) if cers else None}
    both = agree = agree_wrong = 0
    for g in rows:
        p = preds.get(g["photo_file"], {})
        w = (p.get("amount_words", {}).get("normalised") or {}).get("amount_paise")
        fi = (p.get("amount_figures", {}).get("normalised") or {}).get("amount_paise")
        gt = int(g["amount_paise"])
        both += w == gt and fi == gt
        agree += w is not None and w == fi
        agree_wrong += w is not None and w == fi and w != gt
    res["amounts"] = {"n": len(rows), "both_correct": both, "words_eq_figures": agree, "agree_but_wrong": agree_wrong}
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("before", type=Path)
    ap.add_argument("after", type=Path)
    ap.add_argument("--md", type=Path)
    a = ap.parse_args()
    rows_all = [r for r in csv.DictReader(open(LABELS, encoding="utf-8")) if r["photo_file"]]
    b, af = load(a.before), load(a.after)
    lines = []
    for split, writers in (("dev (writer 1)", {"1"}), ("TEST (writer 2, held out)", {"2"}), ("all", {"1", "2"})):
        rows = [r for r in rows_all if r["writer_id"].strip() in writers]
        sb, sa = score(b, rows), score(af, rows)
        lines += [f"\n### {split} - {len(rows)} cheques\n", "| field | exact before | exact after | confident after | silent errors after | CER before | CER after |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for f in FIELDS:
            x, y = sb[f], sa[f]
            pct = lambda k, d: f"{d[k]}/{d['n']} ({100 * d[k] / max(1, d['n']):.0f}%)"  # noqa: E731
            lines.append(f"| {f} | {pct('exact', x)} | **{pct('exact', y)}** | {y['confident']} | {y['silent']} (before {x['silent']}) | "
                         f"{x['cer'] if x['cer'] is not None else '–'} | {y['cer'] if y['cer'] is not None else '–'} |")
        A, B = sb["amounts"], sa["amounts"]
        lines.append(f"\nAmounts: both words and figures correct {A['both_correct']} -> **{B['both_correct']}** of {B['n']}; "
                     f"words = figures {A['words_eq_figures']} -> {B['words_eq_figures']}; agree-but-wrong {A['agree_but_wrong']} -> {B['agree_but_wrong']}")
    text = "\n".join(lines)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    if a.md:
        a.md.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
