"""Score a pipeline's predictions against ground truth.

    python -m eval.run_eval --pred preds.jsonl --gt data/synth/v1/test/gt.jsonl --out reports/<name>/
    (--gt may be repeated, e.g. synthetic test + printout; groups are reported SEPARATELY.)

Writes report.json and report.md. Groups (synthetic / public / printout) are
never averaged together — there is deliberately no "overall" number.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import yaml

from synth.schema import ChequeGT

from .metrics import evaluate_group
from .schema import ChequePrediction


def load_gt(paths: list[Path]) -> list[ChequeGT]:
    out: list[ChequeGT] = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            out.extend(ChequeGT.model_validate_json(line) for line in fh if line.strip())
    return out


def load_preds(path: Path) -> dict[str, ChequePrediction]:
    preds: dict[str, ChequePrediction] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                p = ChequePrediction.model_validate_json(line)
                preds[p.image_id] = p
    return preds


def _fmt(v: object, pct: bool = True) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v * 100:.1f}%" if pct else f"{v:.3f}"
    return str(v)


def render_markdown(report: dict) -> str:
    lines = [
        f"# Evaluation report — {report['name']}",
        "",
        f"- pipeline(s): {', '.join(report['pipelines']) or 'n/a'}",
        f"- eval config: `{report['eval_config_version']}`; GT: {', '.join(report['gt_files'])}",
        f"- predictions: {report['n_predictions']}",
        "",
        "> Groups are reported separately and **never averaged together**. "
        "`coverage` = share of fields the pipeline marked *confident*; "
        "`silent error` = critical field marked confident but wrong (share of all GT items). "
        "Missing predictions count as `not_detected` (and as wrong for exact match).",
        "",
    ]
    for group, g in report["groups"].items():
        lines += [f"## Group: {group}", ""]
        meta = (report.get("group_meta") or {}).get(group)
        if meta:
            if meta.get("capture"):
                lines.append(f"- capture conditions: {meta['capture']}")
            lines += [f"- date plausibility window while reading: "
                      + (f"**on** (reference: {meta.get('window_reference')})" if meta.get("date_window") else "**off**"), ""]
        if g is None:
            lines += ["_No ground truth in this group for this run._", ""]
            continue
        cl = g["cheque_level"]
        lines += [
            f"- cheques: {g['n_cheques']} (missing predictions: {g['missing_predictions']})",
            f"- cheques with ≥1 silent critical error: {_fmt(cl['silent_error_cheque_rate'])}",
            "",
            "| field | n | detected | exact | CER | coverage | acc@confident | silent err | ECE |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for f, s in g["fields"].items():
            lines.append(f"| {f} | {s['n']} | {_fmt(s['detected_rate'])} | {_fmt(s['exact_match'])} | "
                         f"{_fmt(s['cer_mean'], pct=False)} | {_fmt(s['coverage'])} | {_fmt(s['accuracy_when_confident'])} | "
                         f"{_fmt(s['silent_error_rate'])} | {_fmt(s['ece'], pct=False)} |")
        lines += ["", "Normalised values (exact match only):", "",
                  "| value | n | detected | exact | coverage | acc@confident | silent err | ECE |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for k, s in g["normalised"].items():
            lines.append(f"| {k} | {s['n']} | {_fmt(s['detected_rate'])} | {_fmt(s['exact_match'])} | {_fmt(s['coverage'])} | "
                         f"{_fmt(s['accuracy_when_confident'])} | {_fmt(s['silent_error_rate'])} | {_fmt(s['ece'], pct=False)} |")
        fonts = {f: s["exact_by_font"] for f, s in g["fields"].items() if s["exact_by_font"]}
        if fonts:
            lines += ["", "Handwritten exact match by GT font:", ""]
            for f, by in fonts.items():
                lines.append(f"- **{f}**: " + ", ".join(f"{k} {_fmt(v)}" for k, v in by.items()))
        lines.append("")
    if report.get("notes"):
        lines += ["## Notes", ""] + [f"- {n}" for n in report["notes"]] + [""]
    return "\n".join(lines)


def run(pred_path: Path, gt_paths: list[Path], out_dir: Path, cfg_path: Path, name: str | None = None,
        notes: list[str] | None = None) -> dict:
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    gts = load_gt(gt_paths)
    preds = load_preds(pred_path)
    by_group: dict[str, list[ChequeGT]] = defaultdict(list)
    for g in gts:
        by_group[g.group].append(g)
    groups = {grp: (evaluate_group(by_group[grp], preds, cfg) if by_group.get(grp) else None) for grp in cfg["groups"]}
    from .groups import load_group_settings

    report = {
        "name": name or out_dir.name,
        "eval_config_version": cfg["version"],
        "gt_files": [str(p) for p in gt_paths],
        "n_predictions": len(preds),
        "pipelines": sorted({p.pipeline for p in preds.values()}),
        "groups": groups,
        # capture conditions + run settings (e.g. date window on/off) per group, from config/eval.yaml
        "group_meta": {g: s.model_dump() for g, s in load_group_settings(cfg_path).items()},
        "notes": notes or [],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    (out_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--gt", required=True, action="append")
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default="config/eval.yaml")
    ap.add_argument("--name")
    ap.add_argument("--note", action="append", default=[])
    args = ap.parse_args(argv)
    run(Path(args.pred), [Path(g) for g in args.gt], Path(args.out), Path(args.config), args.name, args.note)
    print(f"wrote {Path(args.out) / 'report.md'}")


if __name__ == "__main__":
    main()
