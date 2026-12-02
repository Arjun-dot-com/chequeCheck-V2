"""Phase 9: run ONE version of the pipeline over a fixed image manifest and dump raw predictions (no scoring here).

    venv\\Scripts\\python eval\\p9_predict.py --code-root <checkout> --manifest m.json --out preds.json [--label current]

Version-agnostic on purpose: it imports only the pipeline of the checkout given by --code-root (cv_core extraction,
quality, validation) and adapts to what that version offers (format identifier, fallback profiles, format-aware rules),
so the SAME images can be run through the baseline commit and the current tree. Scoring happens elsewhere
(eval/p9_eval.py), with ground truth the pipeline never sees.

Recorded per cheque: every field's value / raw text / state / confidence / detector source, the decision, rule outcomes,
format result, wall time. Recorded per run: model load time, peak GPU memory (torch allocator), peak process RAM, failures.
"""

from __future__ import annotations

import argparse
import datetime as dt
import inspect
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path


def _accepts(fn: object, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code-root", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--today", default="2026-12-02", help="fixed 'today' so stale / post-dated checks are reproducible")
    a = ap.parse_args()
    root = Path(a.code_root).resolve()
    manifest = json.loads(Path(a.manifest).read_text(encoding="utf-8"))
    out_path = Path(a.out).resolve()  # resolve BEFORE changing into the checkout under test
    data_root = Path(a.manifest).resolve().parents[2]  # manifest lives in <repo>/reports/evaluation/; image paths are repo-relative
    for item in manifest:
        item["image_path"] = str(data_root / item["image_path"])
    os.chdir(root)
    sys.path.insert(0, str(root))
    sys.stdout.reconfigure(encoding="utf-8")

    import cv2
    import psutil
    import torch

    proc = psutil.Process()
    peak_rss = [proc.memory_info().rss]
    stop = threading.Event()

    def sample_rss() -> None:  # 0.2 s sampling of resident memory
        while not stop.is_set():
            peak_rss[0] = max(peak_rss[0], proc.memory_info().rss)
            time.sleep(0.2)
    threading.Thread(target=sample_rss, daemon=True).start()

    t0 = time.perf_counter()
    from cv_core.extraction import ChequeExtractor
    from core.quality import measure
    from validation.engine import RulesEngine, decide, risk_band
    from validation.rules_base import FieldView

    ex = ChequeExtractor(store_dir=None)
    ident, profile_for = None, None
    try:  # present from Phase 3 on
        from cv_core.formats.identify import FormatIdentifier
        from cv_core.formats.profiles import profile_for as _pf

        ident, profile_for = FormatIdentifier.from_registry(root / "models" / "registry.json"), _pf
    except Exception as exc:  # noqa: BLE001 - absent in older versions
        print("format identifier not available in this version:", type(exc).__name__)
    rules = RulesEngine()
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    load_s = time.perf_counter() - t0
    today = dt.date.fromisoformat(a.today)
    ctx_kwargs = {k for k in ("cheque_format", "geometry", "image_size") if _accepts(rules.context, k)}
    fb = _accepts(ex.extract, "fallback_profile")

    out = []
    for i, item in enumerate(manifest, 1):
        rec: dict = {"sample_id": item["sample_id"]}
        t1 = time.perf_counter()
        try:
            img = cv2.imread(item["image_path"], cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError("unreadable image")
            q = measure(img)
            fmt = ident.identify(img) if ident is not None else None
            prof = profile_for(fmt.format) if fmt is not None and profile_for is not None else None
            kw = {"date_window": False, "reference_date": today}
            if fb and prof is not None:
                kw["fallback_profile"] = prof
            res = ex.extract(img, **kw)
            fields = {k: FieldView(state=v.state, value=v.value_normalised, raw_text=v.raw_text, confidence=v.confidence,
                                   evidence=v.evidence, source=(res.detections.get(k) or {}).get("source")) for k, v in res.fields.items()}
            extra = {}
            if "cheque_format" in ctx_kwargs:
                extra["cheque_format"] = fmt.model_dump() if fmt is not None else None
            if "geometry" in ctx_kwargs:
                extra["geometry"] = {k: {"box": d.get("box_in_original") or d.get("box"), "source": d.get("source")} for k, d in res.detections.items()}
            if "image_size" in ctx_kwargs:
                extra["image_size"] = (img.shape[1], img.shape[0])
            ctx = rules.context("presenting", fields, today, q, None, **extra)
            checks = rules.run(ctx)
            if any(c.rule_id == "IQ-01" and c.failed for c in checks):
                checks = [c for c in checks if c.rule_id == "IQ-01"]
            d = decide(checks, fields, risk_band(checks), list(rules.cfg["critical_fields"]["presenting"]))
            rec.update({
                "ok": True,
                "format": None if fmt is None else {"format": fmt.format, "status": fmt.status, "layout": fmt.layout,
                                                     "similarity": fmt.similarity, "margin": fmt.margin},
                "fields": {k: {"state": v.state, "value": v.value_normalised, "raw_text": v.raw_text, "confidence": v.confidence,
                               "source": (res.detections.get(k) or {}).get("source")} for k, v in res.fields.items()},
                "detections": {k: {"source": d2.get("source"), "box": d2.get("box_in_original") or d2.get("box")} for k, d2 in res.detections.items()},
                "decision": {"outcome": d.outcome, "step": d.step, "deciding_rule": d.deciding_rule, "reasons": d.reasons[:6]},
                "checks": {c.rule_id: c.outcome for c in checks},
                "quality": q.model_dump(),
            })
        except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
            rec.update({"ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1500:]})
        rec["sec"] = round(time.perf_counter() - t1, 3)
        out.append(rec)
        print(f"{i}/{len(manifest)} {item['sample_id']} {rec['sec']}s {'ok' if rec['ok'] else rec['error']}", flush=True)
    stop.set()
    gpu = {}
    if torch.cuda.is_available():
        gpu = {"device": torch.cuda.get_device_name(0), "peak_allocated_mb": round(torch.cuda.max_memory_allocated() / 2**20, 1),
               "peak_reserved_mb": round(torch.cuda.max_memory_reserved() / 2**20, 1)}
    meta = {"label": a.label, "code_root": root.name, "n": len(out), "load_s": round(load_s, 2), "gpu": gpu,
            "peak_rss_mb": round(peak_rss[0] / 2**20, 1), "today": a.today,
            "format_identifier": ident is not None, "fallback_profiles": fb, "format_aware_rules": "cheque_format" in ctx_kwargs,
            "rules_version": rules.version}
    out_path.write_text(json.dumps({"meta": meta, "items": out}, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
