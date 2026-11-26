"""Compose reports/final/REPORT.md (+ final.json) from the final evaluation artefacts.

    python -m eval.final_report

Inputs: reports/final/synth_test/{preds.jsonl,summary.json} (eval.final_eval), reports/v1_baseline/report.json,
reports/v1_trocr_oracle_boxes/report.json, the ACTIVE detector + signature registry entries' reports,
and data/printout/gt.jsonl if the printout set exists. Groups are never averaged.
"""

from __future__ import annotations

import json
from pathlib import Path

from cv_core.model_registry import ModelRegistry

from .run_eval import run as run_eval

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "reports" / "final"


def _pct(v: object) -> str:
    return "n/a" if v is None else f"{float(v) * 100:.1f}%"  # type: ignore[arg-type]


def main() -> None:
    from .groups import load_group_settings

    gs = load_group_settings()
    syn = OUT / "synth_test"
    summary = json.loads((syn / "summary.json").read_text(encoding="utf-8"))
    gts = [REPO / "data/synth/v1/test/gt.jsonl"]
    printout = REPO / "data/printout/gt.jsonl"
    if printout.is_file():
        gts.append(printout)
    v2 = run_eval(syn / "preds.jsonl", gts, OUT / "fields", REPO / "config/eval.yaml", name="v2_final",
                  notes=["V2 final pipeline (trained detector + field readers + synthetic_only thresholds)"])
    v1 = json.loads((REPO / "reports/v1_baseline/report.json").read_text(encoding="utf-8"))
    v1o = json.loads((REPO / "reports/v1_trocr_oracle_boxes/report.json").read_text(encoding="utf-8"))
    reg = ModelRegistry(REPO / "models/registry.json")
    det, sig = reg.get_active("field_detector"), reg.get_active("signature_verifier")
    det_m = json.loads((REPO / "reports/detector" / det.version / "metrics.json").read_text(encoding="utf-8")) if det else None
    sig_m = json.loads((REPO / "reports/signature" / sig.version / "metrics.json").read_text(encoding="utf-8")) if sig else None

    L = ["# ChequeCheck V2 — final evaluation", "",
         "All numbers are on **synthetic** data unless stated. Evaluation groups are reported separately and never averaged.",
         "", "## Sample sizes", "",
         f"- synthetic test split (held-out handwriting fonts): **n = {summary['n']} cheques**",
         f"- printout (real handwriting on printed templates): **n = {0 if not printout.is_file() else sum(1 for _ in printout.open())}**"
         + ("" if printout.is_file() else " — not labelled yet, so no real-handwriting result exists")
         + f" (capture: {gs['printout'].capture}; date window while reading: {'on' if gs['printout'].date_window else 'off'})",
         "- public real cheques: n = 0 (no labelled set)",
         f"- signature verifier: CEDAR test signers = {sig_m['writers']['test'] if sig_m else 'n/a'} writers, "
         f"{sig_m['pairs']['test'] if sig_m else 'n/a'} pairs", ""]
    g1, g2 = v1["groups"]["synthetic"], v2["groups"]["synthetic"]
    L += ["## Fields — V1 vs V2 (synthetic test)", "",
          f"Cheques with ≥1 *silent* critical error (critical field marked confident but wrong): "
          f"V1 {_pct(g1['cheque_level']['silent_error_cheque_rate'])} (V1 detected nothing) · "
          f"V1 recogniser on perfect boxes {_pct(v1o['groups']['synthetic']['cheque_level']['silent_error_cheque_rate'])} · "
          f"**V2 {_pct(g2['cheque_level']['silent_error_cheque_rate'])}**", "",
          "| value | V1 exact | V2 exact | V2 coverage (confident) | V2 accuracy when confident | V2 silent error |",
          "|---|---|---|---|---|---|"]
    for k, s in g2["normalised"].items():
        b = g1["normalised"].get(k, {})
        L.append(f"| {k} | {_pct(b.get('exact_match'))} | {_pct(s['exact_match'])} | {_pct(s['coverage'])} | "
                 f"{_pct(s['accuracy_when_confident'])} | {_pct(s['silent_error_rate'])} |")
    for f in ("payee", "account_number", "ifsc", "micr_line"):
        s, b = g2["fields"][f], g1["fields"].get(f, {})
        L.append(f"| {f} (text) | {_pct(b.get('exact_match'))} | {_pct(s['exact_match'])} | {_pct(s['coverage'])} | "
                 f"{_pct(s['accuracy_when_confident'])} | {_pct(s['silent_error_rate'])} |")
    L += ["", "## Decisions (synthetic test, V2)", "",
          f"Evaluation clock: {summary['eval_clock']}. *Automated* = APPROVED / REJECTED / ON_HOLD / RECAPTURE without a human. "
          "*Silent decision error* = automated decision that differs from the oracle decision (same rules on the ground-truth values).", "",
          "| mode | automation rate | automated (n) | silent decision errors | system decisions | oracle decisions |", "|---|---|---|---|---|---|"]
    for mode, m in summary["modes"].items():
        L.append(f"| {mode} | {_pct(m['automation_rate'])} | {m['n_automated']} | {m['silent_decision_errors']} "
                 f"({_pct(m['silent_decision_error_rate_of_automated'])} of automated) | {m['decisions']} | {m['oracle_decisions']} |")
    if summary.get("redecided"):
        L += ["", f"Rules version {summary.get('rules_version')} ({summary['redecided']}). With the previous rules-1.0.0, paying mode "
              "automated 19 cheques (3.8%, all REJECTED) of which **2 were wrong (10.5%)**: one verified 'leaf not issued' caused by a "
              "misread account number that the bank did not know, one verified 'insufficient funds' resting on a confidently misread "
              "amount-in-words while the figures read was uncertain. rules-1.1.0 makes both cases unverifiable (review), which removes "
              "the silent decision errors and — because amount-in-figures is never confident — also removes all automation for now."]
    L += ["", f"SG-01 outcomes (paying mode): {summary['sg01_outcomes_paying']}.", "",
          "## Performance", "",
          f"- per-cheque latency (extraction + rules, both modes): mean {summary['latency_ms']['mean']} ms, p50 {summary['latency_ms']['p50']} ms, "
          f"p95 {summary['latency_ms']['p95']} ms (RTX 4050 laptop, 6 GB)",
          f"- VRAM peak (torch allocated, all models loaded): {summary['vram_peak_mb']} MB", ""]
    if det_m:
        L += ["## Field detector", "", f"- {det.id}: synthetic test (held-out fonts) mAP50 **{det_m['mAP50']}**, mAP50-95 **{det_m['mAP50_95']}**", ""]
    if sig_m:
        t = sig_m["test"]
        L += ["## Signature verifier (public data, writer-independent)", "",
              f"- {sig.id}: CEDAR test signers — **EER {t['eer']}**, ROC AUC {t['roc_auc']}",
              f"- thresholds (chosen on validation signers): t_low {sig_m['thresholds']['t_low']} (test FAR {t['at_t_low']['far']}, FRR {t['at_t_low']['frr']}), "
              f"t_high {sig_m['thresholds']['t_high']} (test FAR {t['at_t_high']['far']}, FRR {t['at_t_high']['frr']})",
              f"- genuine pairs falling in the uncertain band: {_pct(t['bands_genuine']['uncertain'])} — the verifier is weak; most cheques go to review", ""]
    L += ["## Honest limits", "",
          "- No real-cheque or real-handwriting evaluation yet (printout n = 0). Every accuracy number above is synthetic.",
          "- Amount-in-figures and date are never marked confident (no threshold reached 99% on synthetic validation), so nearly every "
          "cheque needs a human: the automation rate is low by design until those readers improve (e.g. fine-tuned TrOCR).",
          "- Thresholds are calibrated on synthetic data only (`synthetic_only`); signature thresholds on CEDAR only.",
          "- The demo set found a confident misread the synthetic data never exposed (repeated zeros in account numbers); a guard now caps such reads at uncertain.",
          "- Automation is 0% on the synthetic test set: every cheque currently goes to a human reviewer. The oracle column shows what "
          "perfect readers would allow (presenting: all APPROVED; paying: 45 APPROVED / 155 REJECTED / 300 review, the latter mostly "
          "because the signature verifier is in its uncertain band).",
          "- Latency and decisions were measured with the evaluation clock described above, not the real calendar.",
          ""]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "REPORT.md").write_text("\n".join(L), encoding="utf-8")
    (OUT / "final.json").write_text(json.dumps({"summary": summary, "fields_v2": v2["groups"], "fields_v1": v1["groups"],
                                                 "detector": det_m and {k: det_m[k] for k in ("mAP50", "mAP50_95", "per_class")},
                                                 "signature": sig_m and sig_m["test"]}, indent=1), encoding="utf-8")
    print(f"wrote {OUT / 'REPORT.md'}")


if __name__ == "__main__":
    main()
