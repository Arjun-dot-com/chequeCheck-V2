"""Phase 9 evaluation driver (current tree): manifest -> (p9_predict.py per version) -> scoring -> report data.

    python -m eval.p9_eval manifest                     # reports/evaluation/manifest.json (test splits only)
    python -m eval.p9_eval score --preds P --label L    # reports/evaluation/metrics_<L>.json
    python -m eval.p9_eval format                       # format identification on every test split + constructed negatives
    python -m eval.p9_eval detection                    # detector mAP / P / R per field on CTS-2010 synthetic test

Scoring rules (no invented accuracy):
* Every metric is computed per dataset; a combined number is never shown without the per-dataset ones next to it.
* A field is scored only where ground truth exists, and each metric names its label source. Everything else is listed
  as UNEVALUATED with the reason.
* Text metrics (CER / WER) compare the reader's raw text with the transcription after the same normalisation for both
  (upper case, collapsed whitespace); value metrics compare normalised values (paise, ISO date, code).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "reports" / "evaluation"
N_SYNTH = 120
FIELDS = ("payee", "amount_words", "amount_figures", "date", "ifsc", "account_number", "micr_line")


# ------------------------------------------------------------------ manifest
def manifest() -> list[dict]:
    from dataio import load

    items = []
    for ds, split, n in (("cts2010_synthetic", "test", N_SYNTH), ("cts2010_printout", "test", None), ("idrbt", "test", None)):
        for s in load(ds, split)[:n]:
            items.append({"sample_id": s.sample_id, "dataset": ds, "image_path": s.image_path})  # repo-relative
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "manifest.json").write_text(json.dumps(items, indent=1), encoding="utf-8")
    print(Counter(x["dataset"] for x in items))
    return items


# ------------------------------------------------------------------ text metrics
def norm(s: str | None) -> str:
    return " ".join(re.sub(r"[^\w\s/,.-]", " ", (s or "").upper()).split())


def cer(pred: str | None, gt: str) -> float:
    from rapidfuzz.distance import Levenshtein

    g = norm(gt)
    return Levenshtein.distance(norm(pred), g) / max(1, len(g))


def wer(pred: str | None, gt: str) -> float:
    from rapidfuzz.distance import Levenshtein

    g = norm(gt).split()
    return Levenshtein.distance(norm(pred).split(), g) / max(1, len(g))


def payee_norm(s: str | None) -> str:
    return " ".join(re.sub(r"[^A-Z ]", " ", (s or "").upper()).split())


def _tokens(s: str | None) -> set[str]:
    return {t for t in re.split(r"[^A-Z]+", (s or "").upper()) if len(t) >= 2}


# ------------------------------------------------------------------ scoring
def score(preds_path: Path, label: str) -> dict:
    from dataio import load

    preds = json.loads(preds_path.read_text(encoding="utf-8"))
    by = {x["sample_id"]: x for x in preds["items"]}
    out: dict = {"label": label, "meta": preds["meta"], "datasets": {}, "unevaluated": {}}
    for ds in ("cts2010_synthetic", "cts2010_printout", "idrbt"):
        samples = [s for s in load(ds, "test") if s.sample_id in by]
        if not samples:
            continue
        m: dict = {"n": len(samples)}
        items = [by[s.sample_id] for s in samples]
        ok = [x for x in items if x["ok"]]
        m["failures"] = len(items) - len(ok)
        m["sec_per_cheque"] = {"mean": round(sum(x["sec"] for x in items) / len(items), 2),
                               "p95": round(sorted(x["sec"] for x in items)[int(0.95 * (len(items) - 1))], 2)}
        m["decisions"] = dict(Counter((x.get("decision") or {}).get("outcome", "FAILED") for x in items))
        fields: dict = {}
        approved_wrong = 0
        for s in samples:
            p = by[s.sample_id]
            if not p["ok"]:
                continue
            pf = p["fields"]
            wrong_critical = False
            for f in FIELDS:
                gt = s.fields.get(f)
                if gt is None and f == "micr_line" and ds == "idrbt":
                    # no MICR transcription, but the leaf (cheque) number is in the source metadata
                    from dataio.schema import FieldTruth, Provenance

                    gt = FieldTruth(field=f, provenance=Provenance(source="source_metadata", detail="IDRBT leaf number (DATA.xlsx)"))
                if gt is None:
                    continue
                r = pf.get(f) or {"state": "not_detected", "value": None, "raw_text": None}
                fm = fields.setdefault(f, {"n": 0, "label_source": Counter(), "exact": 0, "confident": 0, "confident_wrong": 0,
                                           "not_detected": 0, "cer_sum": 0.0, "wer_sum": 0.0, "n_text": 0, "token_recall_sum": 0.0, "n_tokens": 0})
                fm["label_source"][gt.provenance.source] += 1
                if r["state"] == "not_detected":
                    fm["not_detected"] += 1
                # value exactness
                if f == "payee":
                    if gt.scoring == "exact" or (gt.text and not gt.parts):
                        fm["n"] += 1
                        hit = payee_norm(r.get("raw_text")) == payee_norm(gt.text) or payee_norm(str(r.get("value") or "")) == payee_norm(gt.text)
                        fm["exact"] += hit
                        fm["confident"] += r["state"] == "confident"
                        fm["confident_wrong"] += r["state"] == "confident" and not hit
                        wrong_critical |= r["state"] == "confident" and not hit
                    gt_toks = _tokens(gt.text) | set().union(*(_tokens(v) for v in gt.parts.values())) if (gt.text or gt.parts) else set()
                    if gt_toks:
                        fm["token_recall_sum"] += len(gt_toks & _tokens(r.get("raw_text"))) / len(gt_toks)
                        fm["n_tokens"] += 1
                elif f == "micr_line":
                    true_chq = s.groups.get("cheque") if ds == "idrbt" else (gt.value or {}).get("cheque_number") if isinstance(gt.value, dict) else None
                    if true_chq is None and gt.text:
                        from cv_core.readers.micr import parse_micr

                        pm, _ = parse_micr(gt.text)
                        true_chq = pm.get("cheque_number") if pm else None
                    if true_chq:
                        fm["n"] += 1
                        got = (r.get("value") or {}).get("cheque_number") if isinstance(r.get("value"), dict) else None
                        fm["exact"] += got == true_chq
                        fm["confident"] += r["state"] == "confident"
                        fm["confident_wrong"] += r["state"] == "confident" and got != true_chq
                        wrong_critical |= r["state"] == "confident" and got != true_chq
                        fm["metric"] = "cheque number from the MICR line"
                elif gt.scoring == "exact" and gt.value is not None:
                    fm["n"] += 1
                    hit = r.get("value") == gt.value
                    fm["exact"] += hit
                    fm["confident"] += r["state"] == "confident"
                    fm["confident_wrong"] += r["state"] == "confident" and not hit
                    if f in ("amount_words", "amount_figures", "date"):
                        wrong_critical |= r["state"] == "confident" and not hit
                # text error rates only where the transcription is the text as written
                if gt.text and gt.provenance.source in ("generator", "source_metadata", "human") and not (ds == "idrbt" and f.startswith("amount")):
                    fm["n_text"] += 1
                    fm["cer_sum"] += cer(r.get("raw_text"), gt.text)
                    fm["wer_sum"] += wer(r.get("raw_text"), gt.text)
            if (p.get("decision") or {}).get("outcome") == "APPROVED" and wrong_critical:
                approved_wrong += 1
        # amount agreement
        both = [(s, by[s.sample_id]["fields"]) for s in samples if by[s.sample_id]["ok"]
                and s.fields.get("amount_words") and s.fields["amount_words"].scoring == "exact" and s.fields["amount_words"].value is not None]
        agree_ok = sum(1 for s, pf in both if (pf.get("amount_words") or {}).get("value") == (pf.get("amount_figures") or {}).get("value") == s.fields["amount_words"].value)
        agree_wrong = sum(1 for s, pf in both if (pf.get("amount_words") or {}).get("value") is not None
                          and (pf.get("amount_words") or {}).get("value") == (pf.get("amount_figures") or {}).get("value") != s.fields["amount_words"].value)
        m["amount_agreement"] = {"n": len(both), "both_correct_and_agree": agree_ok, "agree_but_wrong": agree_wrong}
        for f, fm in fields.items():
            fm["label_source"] = dict(fm["label_source"])
            fm["exact_rate"] = round(fm["exact"] / fm["n"], 3) if fm["n"] else None
            fm["cer"] = round(fm["cer_sum"] / fm["n_text"], 3) if fm["n_text"] else None
            fm["wer"] = round(fm["wer_sum"] / fm["n_text"], 3) if fm["n_text"] else None
            fm["payee_token_recall"] = round(fm["token_recall_sum"] / fm["n_tokens"], 3) if fm["n_tokens"] else None
            for k in ("cer_sum", "wer_sum", "token_recall_sum"):
                fm.pop(k)
        m["fields"] = fields
        m["approved_with_wrong_critical_value"] = approved_wrong
        if (preds["meta"].get("format_identifier")):
            m["format"] = dict(Counter(((by[s.sample_id].get("format") or {}).get("format") or "none") for s in samples if by[s.sample_id]["ok"]))
        out["datasets"][ds] = m
    out["unevaluated"] = {
        "idrbt": {"date": "no transcription in the source metadata (annotation workflow exists; no human labels yet)",
                  "payee exact match": "only per-writer text exists, not the combined payee as written; token recall reported instead",
                  "amount CER/WER": "the combined words text is derived by rule, not transcribed as written",
                  "ifsc / account_number": "scored, but against ASSISTANT transcriptions (one per bank), not human labels",
                  "field detection": "no human bounding boxes"},
        "cts2010_printout": {"field detection": "no bounding boxes"},
        "all": {"signature verification": "presenting mode only in this evaluation; no signatory labels for IDRBT/printouts"},
    }
    (OUT / f"metrics_{label}.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["manifest", "score", "format", "detection"])
    ap.add_argument("--preds")
    ap.add_argument("--label")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "manifest":
        manifest()
    elif a.cmd == "score":
        r = score(Path(a.preds), a.label)
        print(json.dumps({k: {f: (v["exact"], v["n"]) for f, v in d["fields"].items()} for k, d in r["datasets"].items()}, indent=1))
    elif a.cmd == "format":
        from eval.p9_format import run as run_format

        run_format()
    else:
        from eval.p9_detection import run as run_det

        run_det()


if __name__ == "__main__":
    main()
