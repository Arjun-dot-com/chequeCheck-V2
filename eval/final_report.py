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
    # the printout group has its own run + report (eval.printout_eval -> reports/printout); its GT is NOT added
    # here because these predictions cover the synthetic test split only (printout cheques would count as missing)
    p_sum_path = REPO / "reports/printout/summary.json"
    p_sum = json.loads(p_sum_path.read_text(encoding="utf-8")) if p_sum_path.is_file() else None
    p_fields_path = REPO / "reports/printout/fields/report.json"
    p_fields = json.loads(p_fields_path.read_text(encoding="utf-8"))["groups"]["printout"] if p_fields_path.is_file() else None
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
         f"- printout (real handwriting on printed templates): **n = {p_sum['n'] if p_sum else 0}**"
         + (" — separate report: [`reports/printout/REPORT.md`](../printout/REPORT.md)" if p_sum else " — no printout run yet")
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
          f"- per-cheque latency (extraction + rules, both modes): p50 {summary['latency_ms']['p50']} ms, "
          f"p95 {summary['latency_ms']['p95']} ms (RTX 4050 laptop, 6 GB; the mean is not shown — a long run can span a system sleep)",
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
    fig, dat = g2["normalised"].get("amount_paise@amount_figures", {}), g2["normalised"].get("date_iso", {})
    pres, pay = summary["modes"]["presenting"], summary["modes"]["paying"]
    L += ["## Honest limits", "",
          ("- Real handwriting: only the printout group (n = "
           f"{p_sum['n']}, few writers, phone scans) — amount from words confident {_pct(p_fields['normalised']['amount_paise@amount_words']['coverage'])}, "
           f"amount from figures confident {_pct(p_fields['normalised']['amount_paise@amount_figures']['coverage'])}, payee confident "
           f"{_pct(p_fields['fields']['payee']['coverage'])}; automation {_pct(p_sum['automation_rate'])}. Every other accuracy number above is synthetic."
           if p_sum and p_fields else "- No real-handwriting evaluation yet. Every accuracy number above is synthetic."),
          f"- Amount in figures is marked confident only by cross-field corroboration with a confident amount in words "
          f"({_pct(fig.get('coverage'))} of synthetic test cheques, {_pct(fig.get('accuracy_when_confident'))} accurate when confident); "
          "on its own the figures reader never reaches the 99% threshold.",
          f"- Dates are always reviewed: the date threshold is null (confident share {_pct(dat.get('coverage'))}). A val-calibrated threshold "
          "for the digit CNN was tried and reverted because it added silent date errors on the synthetic test split.",
          "- Every words/figures mismatch goes to review (EX-01 policy), never to an automatic rejection.",
          f"- Automation on the synthetic test split: presenting {_pct(pres['automation_rate'])} ({pres['n_automated']} cheques), "
          f"paying {_pct(pay['automation_rate'])} ({pay['n_automated']} cheques: {pay['decisions']}); wrong automatic decisions "
          f"{pres['silent_decision_errors']} / {pay['silent_decision_errors']}. The oracle columns show what perfect readers would allow.",
          "- Thresholds are calibrated on synthetic data only (`synthetic_only`); signature thresholds on CEDAR only.",
          "- The demo set found a confident misread the synthetic data never exposed (repeated digits in account numbers); a guard now caps such reads at uncertain.",
          "- Synthetic latency and decisions use the evaluation clock described above (GT date + 10 days), not the real calendar.",
          ""]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "REPORT.md").write_text("\n".join(L), encoding="utf-8")
    (OUT / "final.json").write_text(json.dumps({"summary": summary, "fields_v2": v2["groups"], "fields_v1": v1["groups"],
                                                 "detector": det_m and {k: det_m[k] for k in ("mAP50", "mAP50_95", "per_class")},
                                                 "signature": sig_m and sig_m["test"]}, indent=1), encoding="utf-8")
    print(f"wrote {OUT / 'REPORT.md'}")


if __name__ == "__main__":
    main()
