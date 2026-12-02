"""Phase 6 evaluation: one model configuration, scored SEPARATELY per format and then combined.

    python -m eval.model_eval --tag existing                       # registry-active detector
    python -m eval.model_eval --weights path/best.pt --tag cand    # a candidate detector

Sections (test splits only - never anything a model was trained or tuned on):
  cts2010.detection_synthetic : recall@0.5 / median IoU vs generator boxes (500-leaf synthetic TEST, held-out fonts; --n)
  cts2010.end_to_end          : photographed printouts, writer 2 (test)
  idrbt.end_to_end            : IDRBT split v2 test (writers 6/7 held out in both roles); also per layout
  combined.end_to_end         : printouts + IDRBT pooled, per field
End-to-end = the production ChequeExtractor (format identification -> profile fallback -> readers). A field is scored
only where a label with scoring "exact" exists (IDRBT: consistent derived amounts; assistant-transcribed IFSC/account;
human-annotated dates once they exist). Payee: token recall only. IDRBT detection accuracy is NOT reported: there are
no human boxes yet (see dataio.annotate); once human boxes exist they are scored under idrbt.detection_human.
Writes reports/training/eval_<tag>.json (counts only) and datasets/_eval/eval_<tag>_items.json (git-ignored raw reads).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
EXACT_FIELDS = ("amount_words", "amount_figures", "date", "ifsc", "account_number")


def _tokens(s: str | None) -> set[str]:
    return {t for t in re.split(r"[^A-Z]+", (s or "").upper()) if len(t) >= 2}


def format_references() -> set[str]:
    """Leaves the active format index uses as references (excluded from format accuracy)."""
    import numpy as np

    from cv_core.model_registry import ModelRegistry

    reg = ModelRegistry(REPO / "models" / "registry.json")
    e = reg.get_active("format_identifier")
    if e is None:
        return set()
    meta = json.loads(str(np.load(reg.verified_path(e), allow_pickle=True)["meta"]))
    return {Path(r["source"]).as_posix() for r in meta.get("references", [])}


def score_sample(s, res, fmt) -> dict:  # noqa: ANN001
    f = res.fields
    item = {"sample_id": s.sample_id, "layout": s.layout, "format_true": s.cheque_format, "format_pred": fmt.format,
            "detected": {k: v["source"] for k, v in res.detections.items()}, "fields": {}}
    for name in EXACT_FIELDS:
        gt = s.fields.get(name)
        if gt is None or gt.scoring != "exact" or gt.value is None or name not in f:
            continue
        r = f[name]
        item["fields"][name] = {"gt_source": gt.provenance.source, "pred": r.value_normalised, "state": r.state,
                                "exact": r.value_normalised == gt.value,
                                "silent": r.state == "confident" and r.value_normalised != gt.value}
    gp = s.fields.get("payee")
    if gp is not None and "payee" in f:
        gt_toks = _tokens(gp.text) | set().union(*(_tokens(v) for v in gp.parts.values())) if (gp.text or gp.parts) else set()
        pt = _tokens(f["payee"].raw_text)
        item["fields"]["payee"] = {"token_recall": round(len(gt_toks & pt) / max(1, len(gt_toks)), 3), "raw": f["payee"].raw_text}
    return item


def summarise(items: list[dict], refs: set[str] | None = None) -> dict:
    out: dict = {"n": len(items), "fields": {}}
    for name in EXACT_FIELDS:
        xs = [it["fields"][name] for it in items if name in it["fields"]]
        if xs:
            out["fields"][name] = {"n": len(xs), "exact": sum(x["exact"] for x in xs), "confident": sum(x["state"] == "confident" for x in xs),
                                   "silent_errors": sum(x["silent"] for x in xs),
                                   "label_sources": dict(Counter(x["gt_source"] for x in xs))}
    ps = [it["fields"]["payee"]["token_recall"] for it in items if "payee" in it["fields"]]
    if ps:
        out["fields"]["payee"] = {"n": len(ps), "mean_token_recall": round(sum(ps) / len(ps), 3)}
    aw, af = "amount_words", "amount_figures"
    both = [it for it in items if aw in it["fields"] and af in it["fields"]]
    out["both_amounts_correct"] = f"{sum(it['fields'][aw]['exact'] and it['fields'][af]['exact'] for it in both)}/{len(both)}"
    classes = sorted({k for it in items for k in it["detected"]})
    out["detection_presence"] = {c: dict(Counter(it["detected"].get(c, "none") for it in items)) for c in classes}
    out["template_fallbacks"] = sum(v == "template_fallback" for it in items for v in it["detected"].values())
    ev = [it for it in items if refs is None or it["image_path"] not in refs]
    fam = lambda p: p.split("_")[0]  # noqa: E731  identifier names e.g. "cts2010_synthetic"; the family is "cts2010"
    out["format"] = {"n_scored": len(ev), "correct": sum(fam(it["format_pred"]) == it["format_true"] for it in ev),
                     "unknown": sum(it["format_pred"] == "unknown" for it in ev),
                     "wrong_known_format": sum(fam(it["format_pred"]) not in (it["format_true"], "unknown") for it in ev),
                     "excluded_reference_leaves": len(items) - len(ev)}
    return out


def end_to_end(samples, weights: str | None) -> list[dict]:  # noqa: ANN001
    from cv_core.formats.identify import FormatIdentifier
    from cv_core.formats.profiles import profile_for
    from eval.idrbt_fields import make_extractor

    ex = make_extractor(weights)
    ident = FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    items = []
    for i, s in enumerate(samples, 1):
        t0 = time.perf_counter()
        img = cv2.imread(str(REPO / s.image_path))
        fmt = ident.identify(img)
        prof = profile_for(fmt.format)
        res = ex.extract(img, date_window=False, fallback_profile=prof) if prof is not None else ex.extract(img, date_window=False)
        it = score_sample(s, res, fmt)
        it["image_path"] = s.image_path
        it["sec"] = round(time.perf_counter() - t0, 2)
        items.append(it)
        print(f"{i}/{len(samples)} {s.sample_id} {it['sec']}s", flush=True)
    return items


def human_box_detection(samples, weights: str | None) -> dict | None:  # noqa: ANN001
    """Detector recall@0.5 / median IoU against HUMAN boxes only (None while there are none)."""
    from eval.detector_benchmark import iou
    from eval.idrbt_fields import make_extractor

    pairs = [(s, f, s.best_box(f, human_only=True)) for s in samples for f in s.boxes]
    pairs = [p for p in pairs if p[2] is not None]
    if not pairs:
        return None
    from cv_core.geometry import prepare_image

    ex = make_extractor(weights)
    per: dict[str, list[float]] = {}
    cache: dict[str, dict] = {}
    for s, f, b in pairs:
        if s.sample_id not in cache:
            cache[s.sample_id] = ex.detector.detect(prepare_image(cv2.imread(str(REPO / s.image_path)), deskew=True))
        d = cache[s.sample_id].get(f)
        per.setdefault(f, []).append(iou(list(d.box_in_original), b.box) if d is not None and d.source != "template_fallback" else 0.0)
    import statistics

    return {f: {"n_human_boxes": len(v), "recall@0.5": round(sum(x >= 0.5 for x in v) / len(v), 3), "median_iou": round(statistics.median(v), 3)}
            for f, v in per.items()}


def run(weights: str | None, tag: str, n_synth: int) -> dict:
    from dataio import load
    from eval.detector_benchmark import run as det_run

    printouts, idrbt = load("cts2010_printout", "test"), load("idrbt", "test")
    refs = format_references()
    det = det_run(n_synth, weights, False)["results"]["original"]
    it_p = end_to_end(printouts, weights)
    it_i = end_to_end(idrbt, weights)
    layouts = sorted({it["layout"] for it in it_i})
    report = {
        "tag": tag, "weights": weights or "registry active",
        "data": {"cts2010_synthetic_test_n": n_synth, "cts2010_printout": printouts[0].dataset_version if printouts else None,
                 "idrbt": idrbt[0].dataset_version if idrbt else None},
        "cts2010": {"detection_synthetic": det, "end_to_end": summarise(it_p)},
        "idrbt": {"end_to_end": summarise(it_i, refs),
                  "by_layout": {lay: summarise([x for x in it_i if x["layout"] == lay], refs) for lay in layouts},
                  "detection_human": human_box_detection(idrbt, weights)},
        "combined": {"end_to_end": summarise(it_p + it_i, refs)},
        "sec_per_cheque": round(sum(x["sec"] for x in it_p + it_i) / max(1, len(it_p + it_i)), 2),
    }
    out = REPO / "reports" / "training" / f"eval_{tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    raw = REPO / "datasets" / "_eval" / f"eval_{tag}_items.json"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text(json.dumps(it_p + it_i, indent=1, default=str), encoding="utf-8")
    return report


def _load(tag: str) -> dict:
    return json.loads((REPO / "reports" / "training" / f"eval_{tag}.json").read_text(encoding="utf-8"))


def _f(sec: dict, field: str, key: str) -> int:
    return int(sec["fields"].get(field, {}).get(key, 0))


def _silent(sec: dict) -> int:
    return sum(int(v.get("silent_errors", 0)) for v in sec["fields"].values())


def compare(active_tag: str, cand_tag: str) -> dict:
    """The activation rule of train_detector_multiformat.py, applied mechanically."""
    a, c = _load(active_tag), _load(cand_tag)
    checks = []
    for cls, m in a["cts2010"]["detection_synthetic"].items():
        cm = c["cts2010"]["detection_synthetic"][cls]
        checks.append((f"cts2010 synthetic {cls} recall {m['recall@0.5']} -> {cm['recall@0.5']}", cm["recall@0.5"] >= m["recall@0.5"] - 0.005))
        checks.append((f"cts2010 synthetic {cls} median IoU {m['median_iou']} -> {cm['median_iou']}",
                       (cm["median_iou"] or 0) >= (m["median_iou"] or 0) - 0.01))
    for sec_name, path in (("cts2010 printout", ("cts2010", "end_to_end")), ("idrbt v2", ("idrbt", "end_to_end"))):
        sa, sc = a[path[0]][path[1]], c[path[0]][path[1]]
        for fld in ("amount_words", "amount_figures"):
            checks.append((f"{sec_name} {fld} exact {_f(sa, fld, 'exact')} -> {_f(sc, fld, 'exact')}", _f(sc, fld, "exact") >= _f(sa, fld, "exact")))
        checks.append((f"{sec_name} silent errors {_silent(sa)} -> {_silent(sc)}", _silent(sc) <= _silent(sa)))
    ia, ic = a["idrbt"]["end_to_end"], c["idrbt"]["end_to_end"]
    gain = any(_f(ic, fld, "exact") > _f(ia, fld, "exact") for fld in ("amount_words", "amount_figures"))
    checks.append(("idrbt v2 strict gain in words or figures", gain))
    ok = all(x[1] for x in checks)
    for txt, passed in checks:
        if not passed or "synthetic" not in txt:
            print(("PASS " if passed else "FAIL ") + txt)
    print(f"synthetic checks passed: {sum(p for t, p in checks if 'synthetic' in t)}/{sum(1 for t, _ in checks if 'synthetic' in t)}")
    print("DECISION:", "ACTIVATE" if ok else "KEEP ACTIVE MODEL")
    return {"activate": ok, "checks": checks}


def registry_metrics(rep: dict) -> dict[str, float]:
    m: dict[str, float] = {}
    for cls, v in rep["cts2010"]["detection_synthetic"].items():
        m[f"cts2010_synth_recall50_{cls}"] = float(v["recall@0.5"])
        m[f"cts2010_synth_median_iou_{cls}"] = float(v["median_iou"] or 0)
    for sec, path in (("cts2010_printout", ("cts2010", "end_to_end")), ("idrbt_v2", ("idrbt", "end_to_end")), ("combined", ("combined", "end_to_end"))):
        s = rep[path[0]][path[1]]
        for fld, v in s["fields"].items():
            if "exact" in v:
                m[f"{sec}_{fld}_exact_rate"] = round(v["exact"] / v["n"], 4)
                m[f"{sec}_{fld}_n"] = float(v["n"])
                m[f"{sec}_{fld}_silent_errors"] = float(v["silent_errors"])
            elif "mean_token_recall" in v:
                m[f"{sec}_{fld}_token_recall"] = float(v["mean_token_recall"])
    return m


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights")
    ap.add_argument("--tag")
    ap.add_argument("--n-synth", type=int, default=200)
    ap.add_argument("--compare", nargs=2, metavar=("ACTIVE_TAG", "CANDIDATE_TAG"))
    ap.add_argument("--register-metrics", metavar="MODEL_ID", help="store this run's metrics on a registry entry")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.compare:
        compare(*a.compare)
        return
    if not a.tag:
        ap.error("--tag is required")
    rep = run(a.weights, a.tag, a.n_synth)
    if a.register_metrics:
        from cv_core.model_registry import ModelRegistry

        reg = ModelRegistry(REPO / "models" / "registry.json")
        old = reg.get(a.register_metrics).metrics  # keep earlier metrics (e.g. training-time mAP); add the Phase 6 ones
        reg.update(a.register_metrics, metrics={**old, **registry_metrics(rep)}, eval_report_path=f"reports/training/eval_{a.tag}.json")
    print(json.dumps({k: rep[k] for k in ("cts2010", "idrbt", "combined")}, indent=1, default=str)[:6000])


if __name__ == "__main__":
    main()
