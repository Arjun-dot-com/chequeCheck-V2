"""Phase 9: write the evaluation reports from measured files only (no number is typed by hand).

    python -m eval.p9_report
      reads  reports/evaluation/{metrics_baseline,metrics_current,format,detection,system}.json, attribution_junit.xml
             datasets/_eval/p9_preds_current.json (failure-case listing; IDRBT values are never copied into reports)
      writes reports/evaluation/{REPORT,REGRESSION,ATTRIBUTION,PERFORMANCE}.md
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EV = REPO / "reports" / "evaluation"
DS_LABEL = {"cts2010_synthetic": "CTS-2010 synthetic (test, held-out fonts)", "cts2010_printout": "CTS-2010 printouts (test, writer 2)",
            "idrbt": "IDRBT (v2 test, held-out writers)"}
FIELD_LABEL = {"payee": "Payee", "amount_words": "Amount (words)", "amount_figures": "Amount (figures)", "date": "Date",
               "ifsc": "IFSC", "account_number": "Account number", "micr_line": "MICR cheque number"}


def _load(name: str) -> dict | None:
    p = EV / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _pct(a: int | None, n: int | None) -> str:
    return "—" if not n else f"{a}/{n} ({100 * a / n:.1f}%)"


def _delta(b: int | None, c: int | None) -> str:
    if b is None or c is None:
        return "—"
    d = c - b
    return "0" if d == 0 else f"{d:+d}"


def accuracy_report(base: dict, cur: dict, fmt: dict | None, det: dict | None) -> str:
    L = ["# Phase 9 — Evaluation report", "",
         f"Baseline = **{base['meta']['label']}** (the last commit before Phases 1–8, run from a git worktree with the same model "
         f"weights). Current = **{cur['meta']['label']}**. Both ran over the SAME {cur['meta']['n']} test images "
         f"(reports/evaluation/manifest.json) with the same scoring code (eval/p9_eval.py); 'today' fixed at {cur['meta']['today']}.",
         "", "Every number is per dataset. No combined score is reported on its own. A field is scored only where ground truth "
         "exists, and the label source is named (`generator`, `source_metadata` = shipped transcription, `derived_rule`, "
         "`assistant_transcribed`).", ""]
    # ---- format identification
    if fmt:
        L += ["## 1. Format identification (current; the baseline had none)", "",
              "| dataset | n | correct | unknown | wrong known format |", "|---|---|---|---|---|"]
        for ds, m in fmt["datasets"].items():
            L.append(f"| {DS_LABEL[ds]} | {m['n']} | {_pct(m['correct'], m['n'])} | {m['unknown']} | {m['wrong_known_format']} |")
        L += ["", f"IDRBT bank layout correct when identified: {fmt['datasets']['idrbt']['idrbt_bank_layout_correct']}/"
              f"{fmt['datasets']['idrbt']['correct']}. Reference leaves of the format index excluded: "
              f"{sum(m['excluded_reference_leaves'] for m in fmt['datasets'].values())}.", "",
              "**Confusion matrix** (rows = truth, columns = prediction):", "", "| truth \\ predicted | cts2010 | idrbt | unknown |", "|---|---|---|---|"]
        for t, row in fmt["confusion"].items():
            L.append(f"| {t} | {row.get('cts2010', 0)} | {row.get('idrbt', 0)} | {row.get('unknown', 0)} |")
        neg = fmt["negatives"]
        L += ["", f"**Unknown-format handling** (constructed negatives: text page, blank page, noise, upside-down leaves): "
              f"{neg['reported_unknown']}/{neg['n']} reported unknown. Assigned a format: "
              + (", ".join(f"`{x['case']}` → {x['format']} (similarity {x['similarity']:.3f})" for x in neg["assigned_a_format"]) or "none") + ".", ""]
    # ---- detection
    if det:
        o = det["overall"]
        L += ["## 2. Field detection — CTS-2010 synthetic test (generator boxes; same detector in baseline and current)", "",
              f"Detector `{det['detector']}`; overall P {o['precision']:.3f}, R {o['recall']:.3f}, mAP50 {o['mAP50']:.3f}, "
              f"mAP50-95 {o['mAP50_95']:.3f}.", "", "| field | precision | recall | mAP50 | mAP50-95 |", "|---|---|---|---|---|"]
        for f, m in det["per_field"].items():
            L.append(f"| {f} | {m['precision']:.3f} | {m['recall']:.3f} | {m['mAP50']:.3f} | {m['mAP50_95']:.3f} |" if m else f"| {f} | — | — | — | — |")
        L += ["", "IDRBT and printouts: **detection accuracy not evaluated** (no human boxes). Detection presence / template "
              "fallback on those sets is in §5.", ""]
    # ---- OCR per dataset
    L += ["## 3. Reading accuracy per dataset and field (baseline → current)", "",
          "`exact` = normalised value equals the truth (payee: normalised text; MICR: cheque number). "
          "`confident wrong` = the reader marked the field confident but it was wrong (the dangerous case). "
          "CER/WER only where the label is the text as written.", ""]
    for ds in ("cts2010_synthetic", "cts2010_printout", "idrbt"):
        b, c = base["datasets"].get(ds), cur["datasets"].get(ds)
        if not c:
            continue
        L += [f"### {DS_LABEL[ds]} — n = {c['n']}", "",
              "| field | label source | exact (baseline) | exact (current) | Δ | confident wrong (b → c) | CER (b → c) | WER (b → c) | not detected (b → c) |",
              "|---|---|---|---|---|---|---|---|---|"]
        for f, cm in c["fields"].items():
            bm = (b or {}).get("fields", {}).get(f, {})
            src = ", ".join(cm["label_source"])
            if not cm["n"]:
                tok = f" — payee token recall {bm.get('payee_token_recall')} → {cm.get('payee_token_recall')}" if cm.get("payee_token_recall") is not None else ""
                L.append(f"| {FIELD_LABEL[f]} | {src} | unevaluated | unevaluated | — | — | — | — | {bm.get('not_detected', '—')} → {cm['not_detected']}{tok} |")
                continue
            L.append(f"| {FIELD_LABEL[f]} | {src} | {_pct(bm.get('exact'), bm.get('n'))} | {_pct(cm['exact'], cm['n'])} | {_delta(bm.get('exact'), cm['exact'])} | "
                     f"{bm.get('confident_wrong', '—')} → {cm['confident_wrong']} | {bm.get('cer', '—')} → {cm['cer'] if cm['cer'] is not None else '—'} | "
                     f"{bm.get('wer', '—')} → {cm['wer'] if cm['wer'] is not None else '—'} | {bm.get('not_detected', '—')} → {cm['not_detected']} |")
        ba, ca = (b or {}).get("amount_agreement", {}), c["amount_agreement"]
        L += ["", f"Amount agreement (words = figures = truth): {_pct(ba.get('both_correct_and_agree'), ba.get('n'))} → "
              f"{_pct(ca['both_correct_and_agree'], ca['n'])}; words and figures agreeing on a WRONG amount: "
              f"{ba.get('agree_but_wrong', '—')} → {ca['agree_but_wrong']}.",
              f"Decisions: baseline {b.get('decisions') if b else '—'} → current {c['decisions']}. "
              f"**Approved with a wrong critical value: {b.get('approved_with_wrong_critical_value') if b else '—'} → {c['approved_with_wrong_critical_value']}.**",
              f"Payee token recall: {(b or {}).get('fields', {}).get('payee', {}).get('payee_token_recall')} → {c['fields'].get('payee', {}).get('payee_token_recall')}.",
              ""]
    # ---- unevaluated
    L += ["## 4. Unavailable ground truth (reported as unevaluated)", ""]
    for ds, items in cur["unevaluated"].items():
        for k, why in items.items():
            L.append(f"* **{ds} — {k}**: {why}")
    return "\n".join(L) + "\n"


def failure_cases(cur_preds: dict) -> list[str]:
    from dataio import load

    by = {x["sample_id"]: x for x in cur_preds["items"]}
    L = ["## 5. Known failure cases (current)", ""]
    for ds in ("cts2010_synthetic", "cts2010_printout", "idrbt"):
        rows = []
        for s in load(ds, "test"):
            p = by.get(s.sample_id)
            if not p or not p["ok"]:
                if p:
                    rows.append(f"* `{s.sample_id}`: processing failed ({p.get('error', '')[:80]})")
                continue
            for f in ("amount_words", "amount_figures", "date"):
                gt, r = s.fields.get(f), p["fields"].get(f) or {}
                if gt is not None and gt.scoring == "exact" and gt.value is not None and r.get("state") == "confident" and r.get("value") != gt.value:
                    detail = "" if ds == "idrbt" else f": read {r.get('value')!r}, truth {gt.value!r}"
                    rows.append(f"* `{s.sample_id}` — {FIELD_LABEL[f]} confident but wrong{detail}")
        missing = sum(1 for s in load(ds, "test") if by.get(s.sample_id, {}).get("ok")
                      for f in ("amount_words", "amount_figures", "date", "payee", "micr_line")
                      if (by[s.sample_id]["fields"].get(f) or {}).get("state") == "not_detected")
        fallback = sum(1 for s in load(ds, "test") if by.get(s.sample_id, {}).get("ok")
                       for d in by[s.sample_id]["detections"].values() if d.get("source") == "template_fallback")
        L += [f"**{DS_LABEL[ds]}** — confident-but-wrong amount/date reads: {len([r for r in rows if 'confident' in r])}; "
              f"critical fields not detected: {missing}; template-fallback boxes: {fallback}.", ""] + rows[:25] + \
             ([f"* … {len(rows) - 25} more"] if len(rows) > 25 else []) + [""]
    return L


def regression_report(sysr: dict) -> str:
    L = ["# Phase 9 — Regression report (real application, real models)", "",
         "Each scenario went through `POST /cheques` on the real app (throwaway DB). The acceptable outcomes and safety "
         "properties were written in `eval/p9_system.py` before the run. Every scenario must also satisfy: **an "
         "APPROVED cheque has every critical field confident and, where the truth is known, correct**.", "",
         "| scenario | image | expected | outcome (rule) | format | confident-wrong fields | result |", "|---|---|---|---|---|---|---|"]
    for r in sysr["scenarios"]:
        exp = r["expected"] if isinstance(r["expected"], str) else " / ".join(r["expected"])
        L.append(f"| {r['scenario']} | {r['kind']} | {exp} | {r['outcome']} ({r['deciding_rule']}) | {r['format']} ({r['format_status']}) | "
                 f"{', '.join(r['confident_wrong_fields']) or '—'} | {'PASS' if r['passed'] else 'FAIL: ' + '; '.join(r['problems'])} |")
    o = sysr["override"]
    L += ["", f"**Manual format override** (on `{o['cheque']}`): HTTP {o['status_code']}, format → {o['format_after']} ({o['selection']}), "
          f"recorded by {o['recorded_by']}, before {o['before']}, still awaiting human review: {o['awaiting_review']} — "
          f"**{'PASS' if o['passed'] else 'FAIL'}**.", "",
          f"Scenarios passed: {sum(r['passed'] for r in sysr['scenarios'])}/{len(sysr['scenarios'])}. "
          f"Processing failures: {sysr['system']['processing_failures']}/{sysr['system']['n_cheques']}.", "",
          "Unit-level regression coverage (fakes, every format) lives in the automated suite: "
          "`tests/test_phase7_validation.py`, `tests/test_decision_table.py`, `tests/test_phase5_detection.py` "
          "(CTS-2010 detector gate), `tests/test_api_e2e.py`, `tests/test_phase8_identity.py`, `tests/test_phase9_eval.py`."]
    return "\n".join(L) + "\n"


def attribution_report(sysr: dict) -> str:
    a = sysr["attribution"]
    rows = [("Original uploader is retained", a["uploader_retained"]), ("Receiver (review start) is recorded", a["receiver_recorded"]),
            ("Reviewer identity is recorded (proposal)", a["reviewer_recorded"]), ("Checker identity is recorded", a["checker_recorded"]),
            ("Human corrections retain original values", a["correction_keeps_original"]),
            ("User roles captured at the time", bool(a["roles_at_time"])), ("Audit history persists across an application restart", a["persistent_after_restart"]),
            ("Hash chain verifies after restart", a["chain_verified_after_restart"]),
            ("Historical records cannot be silently altered (DB refuses UPDATE)", a["silent_edit_refused"]),
            ("Identity cannot be spoofed via the request body (422)", a["spoof_body_rejected"]),
            ("Maker cannot check own proposal - Bank Admin holding both permissions (409)", a["self_check_refused"]),
            ("Receiver role cannot act as checker (403)", a.get("receiver_cannot_check")),
            ("Report export recorded under the person", a["report_export_recorded"])]
    L = ["# Phase 9 — User-attribution test report", "",
         f"## A. Real pipeline (eval/p9_system.py, scenario cheque `{a['cheque_scenario']}`)", "", "| requirement | result |", "|---|---|"]
    L += [f"| {k} | {'PASS' if v else 'FAIL'} |" for k, v in rows]
    L += ["", f"Roles recorded per stage: {a['roles_at_time']}", ""]
    jx = EV / "attribution_junit.xml"
    if jx.is_file():
        root = ET.parse(jx).getroot()
        cases = list(root.iter("testcase"))
        L += ["## B. Automated test suite (pytest, fakes for the models)", "", "| test | result |", "|---|---|"]
        for c in cases:
            res = "FAIL" if c.find("failure") is not None or c.find("error") is not None else "SKIP" if c.find("skipped") is not None else "PASS"
            L.append(f"| `{c.get('classname', '').split('.')[-1]}::{c.get('name')}` | {res} |")
        L += ["", f"{sum(1 for c in cases if c.find('failure') is None and c.find('error') is None and c.find('skipped') is None)}/{len(cases)} passed."]
    return "\n".join(L) + "\n"


def performance_report(base: dict, cur: dict, sysr: dict) -> str:
    s = sysr["system"]
    L = ["# Phase 9 — Performance report", "", f"Hardware: {s['gpu_device']}; process memory sampled every 0.2 s.", "",
         "## Batch runs over the test manifest (direct pipeline calls)", "",
         "| | baseline | current |", "|---|---|---|",
         f"| model load (s) | {base['meta']['load_s']} | {cur['meta']['load_s']} |",
         f"| peak GPU allocated (MB) | {base['meta']['gpu'].get('peak_allocated_mb')} | {cur['meta']['gpu'].get('peak_allocated_mb')} |",
         f"| peak GPU reserved (MB) | {base['meta']['gpu'].get('peak_reserved_mb')} | {cur['meta']['gpu'].get('peak_reserved_mb')} |",
         f"| peak process RAM (MB) | {base['meta']['peak_rss_mb']} | {cur['meta']['peak_rss_mb']} |"]
    for ds in ("cts2010_synthetic", "cts2010_printout", "idrbt"):
        b, c = base["datasets"].get(ds, {}), cur["datasets"].get(ds, {})
        L.append(f"| s/cheque {ds} (mean / p95) | {b.get('sec_per_cheque', {}).get('mean')} / {b.get('sec_per_cheque', {}).get('p95')} | "
                 f"{c.get('sec_per_cheque', {}).get('mean')} / {c.get('sec_per_cheque', {}).get('p95')} |")
        L.append(f"| failures {ds} | {b.get('failures')}/{b.get('n')} | {c.get('failures')}/{c.get('n')} |")
    L += ["", "## Real application (current), eval/p9_system.py", "",
          f"* Component loading (all models via `Components.load`): **{s['model_load_s']} s**; GPU allocated after load {s['gpu_allocated_after_load_mb']} MB; "
          f"peak during processing {s['gpu_peak_allocated_mb']} MB; peak process RAM {s['peak_rss_mb']} MB.",
          f"* Upload → decision: median {s['upload_to_decision_s']['median']} s, p95 {s['upload_to_decision_s']['p95']} s (n = {s['upload_to_decision_s']['n']}).",
          f"* Processing failures: {s['processing_failures']}/{s['n_cheques']}.", "", "| API call | n | median (ms) | p95 (ms) | max (ms) |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['median']} | {v['p95']} | {v['max']} |" for k, v in s["api_ms"].items()]
    L += ["", "API timings are in-process (FastAPI TestClient): they exclude network transfer. `POST /cheques` returns after "
          "the file is stored; processing is asynchronous on a single GPU worker."]
    return "\n".join(L) + "\n"


def main() -> None:
    base, cur = _load("metrics_baseline.json"), _load("metrics_current.json")
    fmt, det, sysr = _load("format.json"), _load("detection.json"), _load("system.json")
    preds = json.loads((REPO / "datasets" / "_eval" / "p9_preds_current.json").read_text(encoding="utf-8"))
    rep = accuracy_report(base, cur, fmt, det) + "\n".join(failure_cases(preds)) + "\n"
    rep += (REPO / "reports" / "evaluation" / "NEXT_STEPS.md").read_text(encoding="utf-8") if (EV / "NEXT_STEPS.md").is_file() else ""
    (EV / "REPORT.md").write_text(rep, encoding="utf-8")
    if sysr:
        (EV / "REGRESSION.md").write_text(regression_report(sysr), encoding="utf-8")
        (EV / "ATTRIBUTION.md").write_text(attribution_report(sysr), encoding="utf-8")
        (EV / "PERFORMANCE.md").write_text(performance_report(base, cur, sysr), encoding="utf-8")
    print("written:", [p.name for p in EV.glob("*.md")])


if __name__ == "__main__":
    main()
