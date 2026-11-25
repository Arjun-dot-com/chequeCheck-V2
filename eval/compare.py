"""Side-by-side comparison of two eval reports (report.json), per group and field.

    python -m eval.compare --base reports/v1_baseline/report.json --new reports/p3/synth_test/report.json \
        --out reports/p3/comparison.md [--perf reports/p3/synth_test/perf.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _f(v: object, pct: bool = True) -> str:
    if v is None:
        return "n/a"
    return f"{v * 100:.1f}%" if pct else f"{v:.3f}"  # type: ignore[operator]


def compare(base: dict, new: dict, perf: dict | None = None, extra_notes: list[str] | None = None) -> str:
    lines = [f"# Comparison: {new['name']} vs {base['name']}", "",
             f"- base: {', '.join(base['pipelines'])} ({base['n_predictions']} predictions)",
             f"- new: {', '.join(new['pipelines'])} ({new['n_predictions']} predictions)", "",
             "> Per evaluation group; groups are never averaged. *silent err* = critical field marked "
             "confident but wrong (share of all GT items) — the number that matters most for a validator. "
             "Exact match of normalised values is shown separately below.", ""]
    for group, g_new in new["groups"].items():
        g_base = base["groups"].get(group)
        if g_new is None:
            continue
        lines += [f"## Group: {group}", "",
                  f"Cheques: base {g_base['n_cheques'] if g_base else 'n/a'}, new {g_new['n_cheques']}. "
                  f"Cheques with ≥1 silent critical error: base {_f(g_base['cheque_level']['silent_error_cheque_rate']) if g_base else 'n/a'}, "
                  f"new **{_f(g_new['cheque_level']['silent_error_cheque_rate'])}**.", "",
                  "| field | exact (base → new) | CER (base → new) | coverage (base → new) | acc@confident (base → new) | silent err (base → new) |",
                  "|---|---|---|---|---|---|"]
        for f, s in g_new["fields"].items():
            b = (g_base or {}).get("fields", {}).get(f, {})
            lines.append(f"| {f} | {_f(b.get('exact_match'))} → {_f(s['exact_match'])} | {_f(b.get('cer_mean'), False)} → {_f(s['cer_mean'], False)} | "
                         f"{_f(b.get('coverage'))} → {_f(s['coverage'])} | {_f(b.get('accuracy_when_confident'))} → {_f(s['accuracy_when_confident'])} | "
                         f"{_f(b.get('silent_error_rate'))} → **{_f(s['silent_error_rate'])}** |")
        lines += ["", "| normalised value | exact (base → new) | coverage (base → new) | acc@confident (base → new) | silent err (base → new) | ECE new |",
                  "|---|---|---|---|---|---|"]
        for k, s in g_new["normalised"].items():
            b = (g_base or {}).get("normalised", {}).get(k, {})
            lines.append(f"| {k} | {_f(b.get('exact_match'))} → {_f(s['exact_match'])} | {_f(b.get('coverage'))} → {_f(s['coverage'])} | "
                         f"{_f(b.get('accuracy_when_confident'))} → {_f(s['accuracy_when_confident'])} | "
                         f"{_f(b.get('silent_error_rate'))} → **{_f(s['silent_error_rate'])}** | {_f(s.get('ece'), False)} |")
        lines.append("")
    if perf:
        lat, vr = perf["latency_ms"], perf["vram_peak_mb"]
        lines += ["## Performance (new)", "",
                  f"- per-cheque latency: mean {lat['mean']} ms, p50 {lat['p50']} ms, p95 {lat['p95']} ms, max {lat['max']} ms (n={perf['n']})",
                  f"- stage means (ms): {perf['stage_ms_mean']}",
                  f"- VRAM peak (torch allocated): max {vr['max']} MB, mean {vr['mean']} MB — {vr['note']}", ""]
    if extra_notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in extra_notes] + [""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--perf")
    ap.add_argument("--note", action="append", default=[])
    args = ap.parse_args(argv)
    base = json.loads(Path(args.base).read_text(encoding="utf-8"))
    new = json.loads(Path(args.new).read_text(encoding="utf-8"))
    perf = json.loads(Path(args.perf).read_text(encoding="utf-8")) if args.perf else None
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(compare(base, new, perf, args.note), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
