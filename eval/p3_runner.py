"""Run the V2 extraction stage over a GT split -> preds.jsonl (eval schema) + per-field scoring records.

    python -m eval.p3_runner --gt data/synth/v1/test/gt.jsonl --out reports/p3/synth_test [--limit N]

Writes <out>/preds.jsonl, <out>/scored.jsonl (field, confidence, correct — used by
calibrate_thresholds.py) and <out>/perf.json (latency per cheque, VRAM peak).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import statistics
import time
from pathlib import Path

from cv_core.readers.base import ReadResult
from synth.schema import ChequeGT

from .schema import Candidate as PredCandidate
from .schema import ChequePrediction, FieldPrediction, ModelRef, Provenance

LOGGER = logging.getLogger("eval.p3_runner")
SCORED_FIELDS = ("payee", "amount_words", "amount_figures", "date", "ifsc", "account_number", "bank_block", "micr_line")
MICR_KEYS = ("cheque_number", "micr_code", "account_short", "txn_code")


def _canon(s: object) -> str:
    return " ".join(str(s or "").upper().split())


def field_correct(field: str, r: ReadResult, gt: ChequeGT) -> bool | None:
    """Is the read's normalised value right? None if GT lacks the field."""
    g = gt.fields.get(field)
    if g is None:
        return None
    v = r.value_normalised
    if v is None:
        return False
    n = g.normalised
    if field in ("amount_words", "amount_figures"):
        return n.get("amount_paise") is not None and v == n.get("amount_paise")
    if field == "date":
        return v == n.get("date_iso")
    if field == "payee":
        return _canon(v) == _canon(n.get("payee") or g.text)
    if field == "ifsc":
        return v == (n.get("ifsc") or g.text)
    if field == "account_number":
        return v == (n.get("account_number") or g.text)
    if field == "bank_block":
        return _canon(v) == _canon(g.text)
    if field == "micr_line":
        return isinstance(v, dict) and all(v.get(k) == n.get(k) for k in MICR_KEYS if n.get(k) is not None)
    return None


def to_prediction(image_id: str, res, pipeline: str = "v2-p3") -> ChequePrediction:  # noqa: ANN001
    fields: dict[str, FieldPrediction] = {}
    for name, r in res.fields.items():
        det = next((s for s in r.provenance if s.get("step") == "detect"), {})
        norm: dict[str, str | int | None] = {}
        v = r.value_normalised
        if name in ("amount_words", "amount_figures"):
            norm["amount_paise"] = v if isinstance(v, int) else None
        elif name == "date":
            norm["date_iso"] = v if isinstance(v, str) else None
        elif name == "micr_line" and isinstance(v, dict):
            norm.update({k: v.get(k) for k in ("cheque_number", "micr_code", "account_short", "txn_code")})
        elif name in ("payee", "ifsc", "account_number") and isinstance(v, str):
            norm[name] = v
        has_value = r.state in ("confident", "uncertain")
        fields[name] = FieldPrediction(
            state=r.state,
            value=(r.raw_text if has_value else None),
            normalised=norm if has_value else {},
            confidence=r.confidence if has_value else None,
            calibrated="synthetic_only" if r.calibration == "synthetic_only" else (True if r.calibration == "calibrated" else False),
            provenance=Provenance(
                input_image_sha256=res.input_sha256,
                preprocessing=res.preprocessing,
                crop_box=det.get("crop_box"), crop_sha256=det.get("crop_sha256"),
                detector=ModelRef(**{k: det["detector"][k] for k in ("model_id", "version", "sha256") if k in det["detector"]})
                if isinstance(det.get("detector"), dict) else None,
                detector_score=det.get("detector_confidence"),
                recogniser=ModelRef(model_id=r.model_ids[0]) if r.model_ids else None,
                raw_output=r.raw_text,
                top_k=[PredCandidate(text=c.text, score=c.score) for c in r.candidates[:5]],
                normalisation=[json.dumps(s, default=str)[:300] for s in r.provenance if s.get("step") not in ("detect", "preprocess")],
                notes=r.reasons + [json.dumps(e, default=str) for e in r.evidence],
            ),
        )
    return ChequePrediction(image_id=image_id, pipeline=pipeline, pipeline_version=res.versions.get("readers_config"), fields=fields)


def run(gt_path: Path, out: Path, limit: int | None = None, extractor=None) -> dict:  # noqa: ANN001
    from cv_core.extraction import ChequeExtractor

    from .groups import load_group_settings

    groups = load_group_settings()
    ex = extractor or ChequeExtractor()
    with open(gt_path, encoding="utf-8") as fh:
        gts = [ChequeGT.model_validate_json(l) for l in fh if l.strip()]
    if limit:
        gts = gts[:limit]
    out.mkdir(parents=True, exist_ok=True)
    lat: list[float] = []
    vram: list[float] = []
    stage: dict[str, list[float]] = {}
    t0 = time.time()
    with open(out / "preds.jsonl", "w", encoding="utf-8", newline="\n") as fp, \
         open(out / "scored.jsonl", "w", encoding="utf-8", newline="\n") as fs:
        for i, gt in enumerate(gts):
            try:
                ts = time.perf_counter()
                gs = groups[gt.group]
                # evaluation clock (only where the group's window is on and referenced to it): the cheque is
                # presented 10 days after its date (same convention as eval.final_eval). Groups with the window
                # OFF (printout) never compute it.
                ref = None
                if gs.date_window and gs.window_reference == "eval_clock" and gt.fields.get("date") \
                        and gt.fields["date"].normalised.get("date_iso"):
                    ref = dt.date.fromisoformat(str(gt.fields["date"].normalised["date_iso"])) + dt.timedelta(days=10)
                res = ex.extract_file(gt_path.parent / gt.image_path, **gs.extract_kwargs(ref))
                lat.append((time.perf_counter() - ts) * 1000)
                for k, v in res.timings_ms.items():
                    stage.setdefault(k, []).append(v)
                if res.vram_peak_mb is not None:
                    vram.append(res.vram_peak_mb)
                pred = to_prediction(gt.image_id, res)
                for f in SCORED_FIELDS:
                    r = res.fields.get(f)
                    if r is None:
                        continue
                    ok = field_correct(f, r, gt)
                    if ok is None:
                        continue
                    fs.write(json.dumps({"image_id": gt.image_id, "field": f, "state": r.state, "confidence": r.confidence,
                                         "has_value": r.value_normalised is not None, "correct": ok,
                                         "fallback": any("TEMPLATE FALLBACK" in x for x in r.reasons),
                                         "font": gt.fields[f].font if f in gt.fields else None}) + "\n")
            except Exception as exc:  # record honestly, keep going
                LOGGER.exception("extraction failed on %s", gt.image_id)
                pred = ChequePrediction(image_id=gt.image_id, pipeline="v2-p3", fields={}, errors=[repr(exc)])
            fp.write(pred.model_dump_json() + "\n")
            if (i + 1) % 25 == 0 or i + 1 == len(gts):
                LOGGER.info("%d/%d (%.2fs/cheque)", i + 1, len(gts), (time.time() - t0) / (i + 1))

    def pct(xs: list[float], q: float) -> float | None:
        return round(sorted(xs)[min(len(xs) - 1, int(q * len(xs)))], 1) if xs else None

    perf = {"n": len(lat), "latency_ms": {"mean": round(statistics.mean(lat), 1) if lat else None, "p50": pct(lat, 0.5),
                                          "p95": pct(lat, 0.95), "max": round(max(lat), 1) if lat else None},
            "stage_ms_mean": {k: round(statistics.mean(v), 1) for k, v in stage.items()},
            "vram_peak_mb": {"max": max(vram) if vram else None, "mean": round(statistics.mean(vram), 1) if vram else None,
                             "note": "torch.cuda.max_memory_allocated per cheque (readers + detector, excludes CUDA context)"}}
    (out / "perf.json").write_text(json.dumps(perf, indent=1), encoding="utf-8")
    return perf


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int)
    args = ap.parse_args(argv)
    print(json.dumps(run(Path(args.gt), Path(args.out), args.limit), indent=1))


if __name__ == "__main__":
    main()
