"""Verify the curated demo cheques against the REAL stack (models + mock bank over HTTP, today's date).

    python -m demo.verify_demo     -> demo/VERIFY_REPORT.md + demo/verify.json

For every case: the automatic system decision (+ deciding rule). Where the automatic decision differs
from the intended one, a reviewer step is simulated: the reviewer confirms the true values of every
non-confident critical field (as a human reading the image would) and proposes the intended outcome;
the decision the system computes on those human-confirmed values is recorded. Nothing is forced:
if the system disagrees, the proposal is refused and that is reported.
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path

from sqlmodel import Session, select

REPO = Path(__file__).resolve().parents[1]
CRIT_FIELDS = ("payee", "amount_words", "amount_figures", "date", "account_number", "micr_line")


def main() -> None:
    from core.components import Components
    from core.db import DecisionRow, get_engine
    from core.orchestrator import Orchestrator, UploadRejected
    from core.review import CheckSubmission, ReviewService, ReviewSubmission
    from eval.final_eval import start_bank

    manifest = json.loads((REPO / "demo" / "cases.json").read_text(encoding="utf-8"))
    if manifest["generated_for_date"] != dt.date.today().isoformat():
        print(f"WARNING: demo set generated for {manifest['generated_for_date']}; run `python -m demo.make_demo` first")
    tmp = Path(tempfile.mkdtemp(prefix="demo_verify_"))
    url, server = start_bank(REPO / "data" / "synth" / "v1" / "bank_seed.json", tmp / "bank.db")
    comps = Components.load(REPO / "models" / "registry.json", url)
    orc = Orchestrator(get_engine(tmp / "app.db"), comps, store_dir=tmp / "store")
    review = ReviewService(orc, checker_amount_limit_paise=1_00_000 * 100)
    rows = []
    for c in manifest["cases"]:
        data = (REPO / c["file"]).read_bytes()
        cid = orc.submit(data, Path(c["file"]).name, c["mode"], actor="demo-verify")
        orc.enqueue(cid).result(timeout=600)
        r = orc.result(cid)
        assert r is not None
        d = r["decision"] or {}
        checks = {x["rule_id"]: x["outcome"] for x in r["checks"]}
        row = {"case": c["case"], "mode": c["mode"], "expected": c["expected"], "expected_rule": c["expected_rule"],
               "auto": d.get("outcome"), "auto_rule": d.get("deciding_rule"),
               "auto_ok": d.get("outcome") == c["expected"],
               "key_checks": {k: checks.get(k) for k in ("EX-01", "RL-01", "RL-02", "AC-03", "AC-05", "SG-01") if checks.get(k)},
               "fields": {f: r["fields"].get(f, {}).get("state") for f in CRIT_FIELDS},
               "reasons": d.get("reasons", [])[:4]}
        # human target: the intended outcome, or for cases intended to reach review the known human resolution
        target = c["expected"] if c["expected"] != "NEEDS_REVIEW" else c.get("human_outcome")
        if d.get("outcome") == "NEEDS_REVIEW" and target:
            t = c["truth"]
            truth = {"payee": t["payee"], "amount_words": str(t["words_paise"]), "amount_figures": str(t["figures_paise"]),
                     "date": t["date"], "account_number": t["account_number"]}
            corr = [{"field": f, "value": v, "reason": "confirmed from the image by the reviewer"}
                    for f, v in truth.items() if r["fields"].get(f, {}).get("state") != "confident"]
            if r["fields"].get("micr_line", {}).get("state") != "confident":
                corr.append({"field": "cheque_number", "value": c["cheque_number"], "reason": "confirmed from the image"})
            try:
                res = review.submit(cid, "demo-reviewer", "demo-reviewer",
                                    ReviewSubmission.model_validate({"corrections": corr, "proposed_outcome": target,
                                                                      "reason": "demo: values confirmed from the image"}))
                after_sys = res["system_decision_after_corrections"]
                final = res["final_outcome"]
                note = f"reviewer proposed {target}; system on confirmed values: {after_sys}"
                if res["checker_required"]:
                    chk = review.check(cid, "demo-checker", "demo-checker",
                                       CheckSubmission.model_validate({"action": "approve", "reason": "demo: second person agrees"}))
                    final = chk["final_outcome"]
                    note += "; checker (different user) approved"
            except UploadRejected as exc:
                with Session(orc.engine) as s:
                    last = s.exec(select(DecisionRow).where(DecisionRow.cheque_id == cid).order_by(DecisionRow.run.desc())).first()  # type: ignore[attr-defined]
                final = None
                note = f"proposal refused: {exc} (system decision {last.outcome if last else None})"
            row.update({"human_target": target, "after_review": final, "after_review_ok": final == target,
                        "corrected_fields": [x["field"] for x in corr], "review_note": note})
        rows.append(row)
        print(f"{c['case']:36s} expected {c['expected']:13s} auto {row['auto']:13s} ({row['auto_rule']})"
              + (f" | human target {row.get('human_target')} -> final {row.get('after_review')}" if "human_target" in row else ""))
    server.should_exit = True  # type: ignore[attr-defined]
    (REPO / "demo" / "verify.json").write_text(json.dumps({"date": dt.date.today().isoformat(), "rows": rows}, indent=1), encoding="utf-8")
    lines = [f"# Demo verification — {dt.date.today().isoformat()}", "",
             "Real models + mock bank over HTTP + today's date. *Intended* = the outcome the SYSTEM should reach on its own",
             "(rules-1.2.0: every words/figures mismatch is intended to go to review, never auto-REJECTED). *Automatic* = decision",
             "with no human. Where the cheque went to review, a reviewer confirms the true values of the non-confident fields and",
             "proposes the human target; a checker (different user) approves where required. *After review* = the final outcome",
             "(the system is never forced: a proposal it disagrees with on hard rules is refused and reported).", "",
             "| case | mode | intended (system) | automatic (deciding rule) | auto ok | human target | after review (final) | ok |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['case']} | {r['mode']} | {r['expected']} | {r['auto']} ({r['auto_rule']}) | {'yes' if r['auto_ok'] else 'NO'} | "
                     f"{r.get('human_target') or '—'} | {r.get('after_review') or '—'} | "
                     f"{'yes' if r.get('after_review_ok') else ('—' if 'after_review' not in r else 'NO')} |")
    lines += ["", "Field states per case (automatic run):", ""]
    for r in rows:
        lines.append(f"- **{r['case']}**: {r['fields']} — key checks {r['key_checks']}" + (f" — {r['review_note']}" if r.get("review_note") else ""))
    (REPO / "demo" / "VERIFY_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
