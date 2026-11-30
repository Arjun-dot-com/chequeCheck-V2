"""Synthetic regression check: old vs new predictions on the SAME synthetic cheques (held-out handwriting fonts).

    python -m eval.synth_compare reports/final/synth_test/preds.jsonl reports/ocr_sprint/synth_after/preds.jsonl

Only image ids present in the NEW file are compared (the new run may use --limit). Reports exact match of the
normalised value, confident share and SILENT errors (confident but wrong) per field.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

GT = Path("data/synth/v1/test/gt.jsonl")
KEYS = {"amount_words": "amount_paise", "amount_figures": "amount_paise", "date": "date_iso", "payee": "payee",
        "ifsc": "ifsc", "account_number": "account_number"}


def load(p: str) -> dict[str, dict]:
    return {(r := json.loads(line))["image_id"]: r["fields"] for line in open(p, encoding="utf-8")}


def main() -> None:
    old, new = load(sys.argv[1]), load(sys.argv[2])
    gt = {}
    for line in open(GT, encoding="utf-8"):
        g = json.loads(line)
        gid = g.get("image_id") or g.get("id") or g.get("account_id")
        gt[gid] = g
    ids = [i for i in new if i in old and i in gt]
    print(f"synthetic test cheques compared: {len(ids)}")
    print(f"{'field':16}{'exact old':>10}{'exact new':>10}{'conf old':>9}{'conf new':>9}{'silent old':>11}{'silent new':>11}")
    for f, k in KEYS.items():
        row = {}
        for name, preds in (("old", old), ("new", new)):
            ex = cf = sil = n = 0
            for i in ids:
                gf = gt[i]["fields"].get(f)
                if gf is None:
                    continue
                want = (gf.get("normalised") or {}).get(k)
                p = preds[i].get(f, {})
                got = (p.get("normalised") or {}).get(k)
                if isinstance(want, str) and isinstance(got, str):
                    want, got = " ".join(want.upper().split()), " ".join(got.upper().split())
                n += 1
                ok = got is not None and got == want
                ex += ok
                cf += p.get("state") == "confident"
                sil += p.get("state") == "confident" and not ok
            row[name] = (ex, cf, sil, n)
        (eo, co, so, n), (en, cn, sn, _) = row["old"], row["new"]
        pct = lambda x: f"{100 * x / max(1, n):.1f}%"  # noqa: E731
        print(f"{f:16}{pct(eo):>10}{pct(en):>10}{pct(co):>9}{pct(cn):>9}{so:>11}{sn:>11}")


if __name__ == "__main__":
    main()
