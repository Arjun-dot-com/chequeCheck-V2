"""Final evaluation (Phase 7): field metrics (P1 harness) + decision-level metrics, both modes.

    python -m eval.final_eval --gt data/synth/v1/test/gt.jsonl --out reports/final/synth_test [--limit N]

Per cheque: extract ONCE with the full V2 extraction stage, then run rules + decision for presenting and
paying mode against the mock bank over real HTTP (in-process uvicorn on a free port, seeded from
bank_seed.json). An ORACLE decision is computed with the same rules on the ground-truth values (all
confident) and the same signature evidence:
  * automation rate        = share of cheques decided without a human (APPROVED / REJECTED / ON_HOLD / RECAPTURE)
  * silent decision error  = automated decision that differs from the oracle decision
Evaluation clock: each cheque is "presented" on its own GT date + 10 days (synthetic dates are random,
so a real calendar date would make most cheques stale/post-dated) — documented in the report.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import socket
import statistics
import threading
import time
from collections import Counter
from pathlib import Path

from synth.schema import ChequeGT

LOGGER = logging.getLogger("eval.final_eval")
AUTOMATED = {"APPROVED", "REJECTED", "ON_HOLD", "RECAPTURE"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_bank(seed_json: Path, db: Path) -> tuple[str, object]:
    import uvicorn

    from mock_bank.app import create_app
    from mock_bank.seed import seed

    seed(seed_json, db)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(str(db)), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    return f"http://127.0.0.1:{port}", server


def gt_field_views(gt: ChequeGT) -> dict:
    from validation.rules_base import FieldView

    f = gt.fields

    def fv(v: object) -> FieldView:
        return FieldView(state="confident", value=v, raw_text=str(v), source="detector")

    n = f["micr_line"].normalised
    return {"payee": fv(f["payee"].normalised.get("payee")), "amount_words": fv(f["amount_words"].normalised["amount_paise"]),
            "amount_figures": fv(f["amount_figures"].normalised["amount_paise"]), "date": fv(f["date"].normalised["date_iso"]),
            "account_number": fv(f["account_number"].text), "ifsc": fv(f["ifsc"].text),
            "micr_line": fv({**n, "bank_code": str(n.get("micr_code", ""))[3:6], "layout": "synthetic_v1"}),
            "signature": FieldView(state="unsupported", source="detector")}


def run(gt_path: Path, out: Path, limit: int | None, seed_json: Path) -> dict:
    import torch

    from core.bank_client import BankClient
    from core.components import Components
    from core.signature_check import signature_evidence
    from validation.engine import RulesEngine, decide, risk_band
    from validation.rules_base import FieldView

    from .groups import load_group_settings
    from .p3_runner import field_correct, to_prediction

    groups = load_group_settings()

    gts = [ChequeGT.model_validate_json(l) for l in gt_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if limit:
        gts = gts[:limit]
    out.mkdir(parents=True, exist_ok=True)
    url, server = start_bank(seed_json, out / "mock_bank_eval.db")
    comps = Components.load("models/registry.json", url)
    bank: BankClient = comps.bank  # type: ignore[assignment]
    rules = RulesEngine()
    rows: list[dict] = []
    lat: list[float] = []
    vram: list[float] = []
    t0 = time.time()
    from core import quality

    import cv2
    import numpy as np

    with open(out / "preds.jsonl", "w", encoding="utf-8", newline="\n") as fp:
        for i, gt in enumerate(gts):
            img_path = gt_path.parent / gt.image_path
            data = img_path.read_bytes()
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if torch.cuda.is_available():
                torch.cuda.reset_peak_memory_stats()
            ts = time.perf_counter()
            q = quality.measure(img)
            gs = groups[gt.group]
            if gt.group != "synthetic":
                # the decision clock below is GT date + 10 days - a synthetic-only simulation (bank seed, oracle decisions)
                raise ValueError(f"final_eval supports the synthetic group only (got {gt.group}); use eval.p3_runner for field metrics")
            today = dt.date.fromisoformat(gt.fields["date"].normalised["date_iso"]) + dt.timedelta(days=10)  # type: ignore[arg-type]
            res = comps.extractor.extract(img, data, **gs.extract_kwargs(today))  # same evaluation clock as the rules
            dets = comps.extractor.last_detections
            fields = {k: FieldView(state=r.state, value=r.value_normalised, raw_text=r.raw_text, confidence=r.confidence,
                                   evidence=r.evidence, source=(dets.get(k).source if dets.get(k) else None)) for k, r in res.fields.items()}
            row: dict = {"image_id": gt.image_id}
            for mode in ("presenting", "paying"):
                sig = None
                if mode == "paying":
                    crop = dets["signature"].crop if "signature" in dets else None
                    acc = fields.get("account_number")
                    sig = signature_evidence(comps.signature, crop, str(acc.value) if acc and acc.usable else None, bank,
                                             dets["signature"].source if "signature" in dets else None)
                for kind, fv in (("system", fields), ("oracle", gt_field_views(gt))):
                    ctx = rules.context(mode, fv, today, q, bank, cheque_ref=f"eval-{gt.image_id}", signature=sig)  # type: ignore[arg-type]
                    checks = rules.run(ctx)
                    d = decide(checks, fv, risk_band(checks), list(rules.cfg["critical_fields"][mode]))
                    row[f"{mode}_{kind}"] = d.outcome
                    row[f"{mode}_{kind}_rule"] = d.deciding_rule
                    if kind == "system" and mode == "paying":
                        sg = next(c for c in checks if c.rule_id == "SG-01")
                        row["sg01"] = sg.outcome
            lat.append((time.perf_counter() - ts) * 1000)
            if torch.cuda.is_available():
                vram.append(torch.cuda.max_memory_allocated() / 2**20)
            row["fields_correct"] = {f: field_correct(f, r, gt) for f, r in res.fields.items() if field_correct(f, r, gt) is not None}
            row["field_states"] = {f: r.state for f, r in res.fields.items()}
            rows.append(row)
            fp.write(to_prediction(gt.image_id, res, pipeline="v2-final").model_dump_json() + "\n")
            if (i + 1) % 25 == 0 or i + 1 == len(gts):
                LOGGER.info("%d/%d (%.2fs/cheque)", i + 1, len(gts), (time.time() - t0) / (i + 1))
    (out / "decisions.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    server.should_exit = True  # type: ignore[attr-defined]

    def pct(xs: list[float], q: float) -> float | None:
        return round(sorted(xs)[min(len(xs) - 1, int(q * len(xs)))], 1) if xs else None

    summary: dict = {"n": len(rows), "eval_clock": "each cheque presented on its GT date + 10 days",
                     "latency_ms": {"mean": round(statistics.mean(lat), 1) if lat else None, "p50": pct(lat, 0.5), "p95": pct(lat, 0.95)},
                     "vram_peak_mb": round(max(vram), 1) if vram else None, "modes": {}}
    for mode in ("presenting", "paying"):
        sysd = [r[f"{mode}_system"] for r in rows]
        auto = [r for r in rows if r[f"{mode}_system"] in AUTOMATED]
        wrong = [r for r in auto if r[f"{mode}_system"] != r[f"{mode}_oracle"]]
        summary["modes"][mode] = {
            "decisions": dict(Counter(sysd)), "oracle_decisions": dict(Counter(r[f"{mode}_oracle"] for r in rows)),
            "automation_rate": round(len(auto) / len(rows), 4) if rows else None, "n_automated": len(auto),
            "silent_decision_errors": len(wrong),
            "silent_decision_error_rate_of_automated": round(len(wrong) / len(auto), 4) if auto else None,
            "silent_decision_error_examples": [{"image_id": r["image_id"], "system": r[f"{mode}_system"], "oracle": r[f"{mode}_oracle"],
                                                "rule": r[f"{mode}_system_rule"]} for r in wrong[:10]],
            "deciding_rules": dict(Counter(r[f"{mode}_system_rule"] for r in rows).most_common(8)),
        }
    summary["sg01_outcomes_paying"] = dict(Counter(r.get("sg01") for r in rows))
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


SG_BAND = {"pass": ("ok", "match"), "fail_verified": ("ok", "mismatch"), "fail_unverified": ("ok", "uncertain"),
           "not_checked": ("missing_reference", None)}


def redecide(gt_path: Path, out: Path, seed_json: Path) -> dict:
    """Re-run rules + decisions from the persisted extraction (preds.jsonl) and the recorded SG-01 band —
    used after a rules change, without re-running the GPU extraction."""
    from core import quality  # noqa: F401  (quality metrics are not persisted; IQ-01 passed for every cheque in the run)
    from eval.schema import ChequePrediction
    from validation.engine import RulesEngine, decide, risk_band
    from validation.rules_base import FieldView

    gts = {g.image_id: g for g in (ChequeGT.model_validate_json(l) for l in gt_path.read_text(encoding="utf-8").splitlines() if l.strip())}
    prev = {json.loads(l)["image_id"]: json.loads(l) for l in (out / "decisions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    preds = [ChequePrediction.model_validate_json(l) for l in (out / "preds.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    url, server = start_bank(seed_json, out / "mock_bank_eval.db")
    from core.bank_client import BankClient

    bank = BankClient(url)
    rules = RulesEngine()
    rows = []
    for p in preds:
        gt = gts[p.image_id]
        fields = {}
        for name, fp in p.fields.items():
            v: object = None
            n = fp.normalised
            if name in ("amount_words", "amount_figures"):
                v = n.get("amount_paise")
            elif name == "date":
                v = n.get("date_iso")
            elif name == "micr_line" and n.get("cheque_number"):
                v = {**n, "bank_code": str(n.get("micr_code") or "")[3:6]}
            elif name in ("payee", "ifsc", "account_number"):
                v = n.get(name)
            elif name == "bank_block":
                v = fp.value
            src = "template_fallback" if fp.provenance.detector is None and fp.provenance.crop_box else "detector"
            fields[name] = FieldView(state=fp.state, value=v, raw_text=fp.value, confidence=fp.confidence, source=src)
        today = dt.date.fromisoformat(gt.fields["date"].normalised["date_iso"]) + dt.timedelta(days=10)  # type: ignore[arg-type]
        status, band = SG_BAND.get(prev[p.image_id].get("sg01") or "not_checked", ("missing_reference", None))
        row: dict = {"image_id": p.image_id, "sg01": prev[p.image_id].get("sg01")}
        for mode in ("presenting", "paying"):
            sig = ({"status": status, "band": band, "crop_source": "detector"} if status == "ok" else {"status": status, "reason": "recorded"}) \
                if mode == "paying" else None
            for kind, fv in (("system", fields), ("oracle", gt_field_views(gt))):
                ctx = rules.context(mode, fv, today, None, bank, cheque_ref=f"eval-{p.image_id}", signature=sig)  # type: ignore[arg-type]
                checks = [c for c in rules.run(ctx) if c.rule_id != "IQ-01"]  # IQ passed for all in the original run
                d = decide(checks, fv, risk_band(checks), list(rules.cfg["critical_fields"][mode]))
                row[f"{mode}_{kind}"], row[f"{mode}_{kind}_rule"] = d.outcome, d.deciding_rule
        rows.append(row)
    server.should_exit = True  # type: ignore[attr-defined]
    (out / "decisions.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    summary["rules_version"] = rules.version
    summary["redecided"] = "decisions recomputed from persisted extraction after a rules change (no re-extraction)"
    for mode in ("presenting", "paying"):
        auto = [r for r in rows if r[f"{mode}_system"] in AUTOMATED]
        wrong = [r for r in auto if r[f"{mode}_system"] != r[f"{mode}_oracle"]]
        summary["modes"][mode] = {
            "decisions": dict(Counter(r[f"{mode}_system"] for r in rows)), "oracle_decisions": dict(Counter(r[f"{mode}_oracle"] for r in rows)),
            "automation_rate": round(len(auto) / len(rows), 4), "n_automated": len(auto), "silent_decision_errors": len(wrong),
            "silent_decision_error_rate_of_automated": round(len(wrong) / len(auto), 4) if auto else None,
            "silent_decision_error_examples": [{"image_id": r["image_id"], "system": r[f"{mode}_system"], "oracle": r[f"{mode}_oracle"],
                                                "rule": r[f"{mode}_system_rule"]} for r in wrong[:10]],
            "deciding_rules": dict(Counter(r[f"{mode}_system_rule"] for r in rows).most_common(8))}
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", default="data/synth/v1/test/gt.jsonl")
    ap.add_argument("--out", default="reports/final/synth_test")
    ap.add_argument("--seed-json", default="data/synth/v1/bank_seed.json")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--redecide", action="store_true", help="recompute decisions from preds.jsonl (after a rules change)")
    args = ap.parse_args(argv)
    if args.redecide:
        print(json.dumps(redecide(Path(args.gt), Path(args.out), Path(args.seed_json))["modes"], indent=1))
        return
    print(json.dumps(run(Path(args.gt), Path(args.out), args.limit, Path(args.seed_json)), indent=1))


if __name__ == "__main__":
    main()
