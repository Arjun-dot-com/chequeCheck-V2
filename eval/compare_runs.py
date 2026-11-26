"""Before/after table for two final-evaluation runs (field metrics + decision metrics).

    python -m eval.compare_runs --before data/eval_before_fixsprint --after reports/final --out reports/final/BEFORE_AFTER.md

``before`` dir: fields_report.json + summary.json;  ``after`` dir: fields/report.json + synth_test/summary.json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROWS = [("fields", "payee"), ("fields", "account_number"), ("fields", "ifsc"), ("fields", "micr_line"),
        ("normalised", "amount_paise@amount_words"), ("normalised", "amount_paise@amount_figures"),
        ("normalised", "date_iso"), ("normalised", "cheque_number")]


def _current_rules_version() -> str:
    import yaml

    p = Path(__file__).resolve().parents[1] / "config" / "rules.yaml"
    return f"{yaml.safe_load(p.read_text(encoding='utf-8')).get('version', 'n/a')} (config at report time)"


def _p(v: object) -> str:
    return "n/a" if v is None else f"{float(v) * 100:.1f}%"  # type: ignore[arg-type]


def table(before_fields: dict, after_fields: dict, before_sum: dict, after_sum: dict) -> tuple[str, dict]:
    b, a = before_fields["groups"]["synthetic"], after_fields["groups"]["synthetic"]
    lines = [f"Synthetic test split, n = {a['n_cheques']} cheques (held-out handwriting fonts). Never averaged with other groups.", "",
             "| field | confident share (before → after) | accuracy when confident (before → after) | silent error (before → after) |",
             "|---|---|---|---|"]
    silent_rise: list[str] = []
    for kind, name in ROWS:
        sb, sa = b[kind].get(name, {}), a[kind].get(name, {})
        lines.append(f"| {name} | {_p(sb.get('coverage'))} → **{_p(sa.get('coverage'))}** | {_p(sb.get('accuracy_when_confident'))} → "
                     f"**{_p(sa.get('accuracy_when_confident'))}** | {_p(sb.get('silent_error_rate'))} → **{_p(sa.get('silent_error_rate'))}** |")
        if (sa.get("silent_error_rate") or 0) > (sb.get("silent_error_rate") or 0) + 1e-9:
            silent_rise.append(name)
    cb, ca = b["cheque_level"]["silent_error_cheque_rate"], a["cheque_level"]["silent_error_cheque_rate"]
    lines += ["", f"Cheques with ≥1 silent critical error: {_p(cb)} → **{_p(ca)}**", "",
              "| mode | automation rate (before → after) | automated n | wrong automatic decisions (before → after) | decisions after |",
              "|---|---|---|---|---|"]
    wrong_rise = []
    for mode in ("presenting", "paying"):
        mb, ma = before_sum["modes"][mode], after_sum["modes"][mode]
        lines.append(f"| {mode} | {_p(mb['automation_rate'])} → **{_p(ma['automation_rate'])}** | {mb['n_automated']} → {ma['n_automated']} | "
                     f"{mb['silent_decision_errors']} → **{ma['silent_decision_errors']}** | {ma['decisions']} |")
        if ma["silent_decision_errors"] > mb["silent_decision_errors"]:
            wrong_rise.append(mode)
    after_rules = after_sum.get("rules_version") or _current_rules_version()
    lines += ["", f"Rules: {before_sum.get('rules_version', 'n/a')} → {after_rules}. "
              f"Evaluation clock: {after_sum.get('eval_clock')}. Latency mean {after_sum['latency_ms']['mean']} ms "
              f"(p95 {after_sum['latency_ms']['p95']}), VRAM peak {after_sum['vram_peak_mb']} MB."]
    verdict = {"silent_error_rise_fields": silent_rise, "cheque_silent_rise": (ca or 0) > (cb or 0) + 1e-9,
               "wrong_decision_rise_modes": wrong_rise}
    return "\n".join(lines), verdict


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--before", default="data/eval_before_fixsprint")
    ap.add_argument("--after", default="reports/final")
    ap.add_argument("--out", default="reports/final/BEFORE_AFTER.md")
    args = ap.parse_args(argv)
    bd, ad = Path(args.before), Path(args.after)
    md, verdict = table(json.loads((bd / "fields_report.json").read_text(encoding="utf-8")),
                        json.loads((ad / "fields" / "report.json").read_text(encoding="utf-8")),
                        json.loads((bd / "summary.json").read_text(encoding="utf-8")),
                        json.loads((ad / "synth_test" / "summary.json").read_text(encoding="utf-8")))
    Path(args.out).write_text("# Fix sprint — before / after (synthetic test)\n\n" + md + "\n", encoding="utf-8")
    print(md)
    print(json.dumps({"verdict": verdict}))


if __name__ == "__main__":
    main()
