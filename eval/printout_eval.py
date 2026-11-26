"""Printout group evaluation: real handwriting on printed templates (data/printout/gt.jsonl).

    python -m eval.printout_eval [--gt data/printout/gt.jsonl] [--out reports/printout] [--clock YYYY-MM-DD]
                                 [--exclude page_XX.jpg ...]

Per cheque, the same stages as the product's presenting mode: image quality (IQ-01) -> full V2 extraction ->
rules -> decision. Group settings come from config/eval.yaml (printout: date plausibility window OFF).
The decision clock is the real calendar date (or --clock) - NEVER derived from the ground-truth date. Writers
used arbitrary dates (2012-2067), so stale / post-dated outcomes say little; field metrics are the point.

Outputs (reports/printout/): preds.jsonl (git-ignored), fields/report.{json,md} (P1 harness, printout group
only), cheques.json (per-cheque GT vs prediction + states + decision), summary.json, REPORT.md.
No result here is averaged with the synthetic group.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import time
from collections import Counter
from pathlib import Path

from synth.schema import ChequeGT

LOGGER = logging.getLogger("eval.printout_eval")
REPO = Path(__file__).resolve().parents[1]
AUTOMATED = {"APPROVED", "REJECTED", "ON_HOLD", "RECAPTURE"}
TABLE_FIELDS = ("amount_words", "amount_figures", "payee", "date")


def _rupees(paise: object) -> str:
    if not isinstance(paise, int):
        return "—" if paise is None else str(paise)
    r, p = divmod(paise, 100)
    s = str(r)
    if len(s) > 3:  # Indian grouping: last 3, then pairs
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return f"₹{s}" + (f".{p:02d}" if p else "")


def _oracle_views(gt: ChequeGT) -> dict:
    """Ground-truth field views for the oracle decision. An invalid written calendar date has no value:
    the oracle treats the date as unreadable (not usable) rather than inventing one."""
    from validation.rules_base import FieldView

    from .final_eval import gt_field_views

    views = gt_field_views(gt)
    if gt.fields.get("date") is None or gt.fields["date"].normalised.get("date_iso") is None:
        views["date"] = FieldView(state="uncertain", value=None, raw_text=gt.fields["date"].text if gt.fields.get("date") else None,
                                  source="detector")
    return views


def _gt_value(gt: ChequeGT, f: str) -> object:
    g = gt.fields.get(f)
    if g is None:
        return None
    if f in ("amount_words", "amount_figures"):
        return g.normalised.get("amount_paise")
    if f == "date":
        return g.normalised.get("date_iso") or f"{g.text} (invalid date)"
    if f == "payee":
        return g.normalised.get("payee")
    return g.text


def run(gt_path: Path, out: Path, clock: dt.date, exclude: set[str]) -> dict:
    import cv2
    import numpy as np
    import torch

    from core import quality
    from cv_core.extraction import ChequeExtractor
    from validation.engine import RulesEngine, decide, risk_band
    from validation.rules_base import FieldView

    from .groups import settings_for
    from .p3_runner import field_correct, to_prediction

    gs = settings_for("printout")
    gts = [ChequeGT.model_validate_json(l) for l in gt_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    gts = [g for g in gts if g.group == "printout"]
    excluded = [g.image_id for g in gts if Path(g.image_path).name in exclude]
    gts = [g for g in gts if Path(g.image_path).name not in exclude]
    out.mkdir(parents=True, exist_ok=True)
    ex = ChequeExtractor()
    rules = RulesEngine()
    rows, lat = [], []
    t0 = time.time()
    with open(out / "preds.jsonl", "w", encoding="utf-8", newline="\n") as fp:
        for i, gt in enumerate(gts):
            img_path = gt_path.parent / gt.image_path
            data = img_path.read_bytes()
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            ts = time.perf_counter()
            q = quality.measure(img)
            res = ex.extract(img, data, **gs.extract_kwargs(None))  # window OFF: no clock, nothing from GT
            dets = ex.last_detections
            fields = {k: FieldView(state=r.state, value=r.value_normalised, raw_text=r.raw_text, confidence=r.confidence,
                                   evidence=r.evidence, source=(dets.get(k).source if dets.get(k) else None)) for k, r in res.fields.items()}
            row: dict = {"image_id": gt.image_id, "photo": Path(gt.image_path).name, "template_id": gt.generator.get("template_id"),
                         "writer_id": gt.flags.get("writer_id"), "label_notes": gt.flags.get("notes"), "date_flag": gt.flags.get("date_flag"),
                         "quality": q.model_dump() if hasattr(q, "model_dump") else None}
            for kind, fv in (("system", fields), ("oracle", _oracle_views(gt))):
                ctx = rules.context("presenting", fv, clock, q, None, cheque_ref=f"printout-{gt.image_id}")  # type: ignore[arg-type]
                checks = rules.run(ctx)
                d = decide(checks, fv, risk_band(checks), list(rules.cfg["critical_fields"]["presenting"]))
                row[f"{kind}_decision"], row[f"{kind}_rule"] = d.outcome, d.deciding_rule
                if kind == "system":
                    row["checks"] = {c.rule_id: c.outcome for c in checks if c.outcome != "not_applicable"}
            lat.append((time.perf_counter() - ts) * 1000)
            row["fields"] = {}
            for f in TABLE_FIELDS:
                r = res.fields.get(f)
                row["fields"][f] = {"gt": _gt_value(gt, f), "gt_text": gt.fields[f].text if gt.fields.get(f) else None,
                                    "pred": r.value_normalised if r else None, "pred_raw": r.raw_text if r else None,
                                    "state": r.state if r else "missing", "confidence": r.confidence if r else None,
                                    "calibration": r.calibration if r else None,
                                    "correct": field_correct(f, r, gt) if r else False}
            row["field_states"] = {f: r.state for f, r in res.fields.items()}
            rows.append(row)
            fp.write(to_prediction(gt.image_id, res, pipeline="v2-final").model_dump_json() + "\n")
            LOGGER.info("%d/%d %s -> %s (%.1fs/cheque)", i + 1, len(gts), row["photo"], row["system_decision"], (time.time() - t0) / (i + 1))
    auto = [r for r in rows if r["system_decision"] in AUTOMATED]
    wrong = [r for r in auto if r["system_decision"] != r["oracle_decision"]]
    summary = {
        "group": "printout", "n": len(rows), "excluded": excluded, "mode": "presenting",
        "decision_clock": f"real calendar date {clock.isoformat()} (not derived from any ground-truth date)",
        "group_settings": gs.model_dump(),
        "readers_versions": {k: v for k, v in (res.versions.items() if rows else [])},  # type: ignore[possibly-undefined]
        "decisions": dict(Counter(r["system_decision"] for r in rows)),
        "oracle_decisions": dict(Counter(r["oracle_decision"] for r in rows)),
        "deciding_rules": dict(Counter(r["system_rule"] for r in rows)),
        "automation_rate": round(len(auto) / len(rows), 4) if rows else None, "n_automated": len(auto),
        "wrong_automatic_decisions": len(wrong),
        "wrong_automatic_examples": [{"image_id": r["image_id"], "system": r["system_decision"], "oracle": r["oracle_decision"]} for r in wrong],
        "latency_ms_p50": sorted(lat)[len(lat) // 2] if lat else None,
    }
    (out / "cheques.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return summary


def _pct(v: object) -> str:
    return "n/a" if v is None else f"{float(v) * 100:.1f}%"  # type: ignore[arg-type]


def _cell(f: str, v: object) -> str:
    if f in ("amount_words", "amount_figures"):
        return _rupees(v)
    return "—" if v in (None, "") else str(v)


def write_report(out: Path, gt_path: Path) -> Path:
    from .run_eval import run as run_eval

    rep = run_eval(out / "preds.jsonl", [gt_path], out / "fields", REPO / "config" / "eval.yaml", name="printout",
                   notes=["printout group only - never averaged with synthetic"])
    g = rep["groups"]["printout"]
    meta = rep["group_meta"]["printout"]
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    rows = json.loads((out / "cheques.json").read_text(encoding="utf-8"))
    L = ["# Printout group — real handwriting on printed templates", "",
         "**Separate from the synthetic results; never averaged with them.** "
         f"n = **{s['n']} cheques**" + (f" (excluded: {', '.join(s['excluded'])})" if s["excluded"] else " (no duplicate page confirmed, none excluded)") + ".",
         "", f"- capture: {meta['capture']}",
         f"- date plausibility window while reading: **{'on' if meta['date_window'] else 'off'}** (writers used arbitrary dates)",
         f"- mode: presenting · decision clock: {s['decision_clock']}",
         f"- writers: {len({r['writer_id'] for r in rows if r['writer_id']})} (writer_id in labels.csv) — small n, few writers: "
         "treat every percentage as indicative only", "",
         "## Fields", "",
         "`confident share` = share marked *confident*; `acc@confident` = accuracy among those; "
         "`silent error` = confident but wrong, as a share of all cheques with that field.", "",
         "| field | n | exact match | confident share | acc@confident | silent error |", "|---|---:|---:|---:|---:|---:|"]
    for f, x in g["fields"].items():
        L.append(f"| {f} (text) | {x['n']} | {_pct(x['exact_match'])} | {_pct(x['coverage'])} | {_pct(x['accuracy_when_confident'])} | "
                 f"{_pct(x['silent_error_rate'])} |")
    for k, x in g["normalised"].items():
        L.append(f"| **{k}** | {x['n']} | **{_pct(x['exact_match'])}** | {_pct(x['coverage'])} | {_pct(x['accuracy_when_confident'])} | "
                 f"{_pct(x['silent_error_rate'])} |")
    L += ["", f"Cheques with ≥1 silent critical error: **{_pct(g['cheque_level']['silent_error_cheque_rate'])}**", "",
          "Text exact match compares the raw transcription (e.g. `Ten thousand only` vs `Rupees Ten Thousand Only` differ); "
          "amounts and dates are judged on the normalised value (`amount_paise@…`, `date_iso`).", "",
          "## Decisions (presenting mode)", "",
          f"- system: {s['decisions']} · deciding rules: {s['deciding_rules']}",
          f"- oracle (same rules on the ground-truth values, same clock): {s['oracle_decisions']}",
          f"- automation rate **{_pct(s['automation_rate'])}** ({s['n_automated']} cheques) · wrong automatic decisions **{s['wrong_automatic_decisions']}**",
          "- the oracle is dominated by RL-01 / RL-02 because the written dates are arbitrary relative to the clock; dates are never "
          "auto-confident (thresholds: date = null), so the system routes those cheques to review.", "",
          "## Per cheque (ground truth vs prediction · state)", "",
          "✓ = predicted value equals ground truth (normalised); state in brackets.", "",
          "| page | tpl | words GT | words pred | figures GT | figures pred | payee GT | payee pred | date GT | date pred | decision |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["photo"]):
        cells = []
        for f in TABLE_FIELDS:
            x = r["fields"][f]
            mark = " ✓" if x["correct"] else ""
            cells += [_cell(f, x["gt"]), f"{_cell(f, x['pred'])}{mark} ({x['state']})"]
        L.append(f"| {r['photo'].removesuffix('.jpg').replace('page_', '')} | {str(r['template_id']).replace('tpl_', '')} | "
                 + " | ".join(cells) + f" | {r['system_decision']} ({r['system_rule']}) |")
    notes = [(r["photo"], r["label_notes"]) for r in rows if r["label_notes"]]
    if notes:
        L += ["", "## Labeller notes (kept verbatim; items marked CHECK were uncertain when labelling)", ""]
        L += [f"- {p}: {n}" for p, n in sorted(notes)]
    flags = [(r["photo"], r["date_flag"]) for r in rows if r["date_flag"]]
    if flags:
        L += ["", "Invalid written dates (kept as text GT, excluded from `date_iso` scoring; oracle treats the date as unreadable): "
              + "; ".join(f"{p} {f}" for p, f in flags)]
    path = out / "REPORT.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", default="data/printout/gt.jsonl")
    ap.add_argument("--out", default="reports/printout")
    ap.add_argument("--clock", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--exclude", nargs="*", default=[], help="photo file names to leave out (e.g. a confirmed duplicate scan)")
    ap.add_argument("--report-only", action="store_true", help="rebuild REPORT.md from existing outputs")
    args = ap.parse_args(argv)
    out, gt = Path(args.out), Path(args.gt)
    if not args.report_only:
        print(json.dumps(run(gt, out, args.clock, set(args.exclude)), indent=1, ensure_ascii=False, default=str))
    print(f"wrote {write_report(out, gt)}")


if __name__ == "__main__":
    main()
