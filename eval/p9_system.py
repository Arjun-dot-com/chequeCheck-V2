"""Phase 9: system-level run of the REAL application (real models, real API, throwaway DB).

    venv\\Scripts\\python -m eval.p9_system      -> reports/evaluation/system.json (+ scenario images in datasets/_eval/p9_scenarios)

1. Model loading time, GPU / RAM use.
2. Regression scenarios through POST /cheques: every scenario states, BEFORE it runs, which outcomes are acceptable
   and which safety properties must hold. The central property for every scenario: an APPROVED cheque must have every
   critical field confident AND (where ground truth is known) correct - i.e. no silent approval.
3. API response times (upload, result, lifecycle, users, PDF) and failure rate.
4. User attribution with the real pipeline: named users upload / review / correct / check; identities, roles,
   original values and history are verified, including after an application restart (persistence) and against a
   spoofing attempt.

Constructed scenario images (rotation, blur, low contrast, occlusion, missing fields, composited amount mismatch, text
page, upside down, noise) are labelled as constructed in the report. Real images: CTS-2010 synthetic test leaves,
one IDRBT test leaf per bank, and the real printout with an impossible written date (31/04).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]
SCEN = REPO / "datasets" / "_eval" / "p9_scenarios"  # git-ignored (some derive from real IDRBT leaves)
TODAY = dt.date(2026, 12, 2)
CRIT = ("payee", "amount_words", "amount_figures", "date", "micr_line")
PW = "eval-pass-12345"


def _payee(s: str | None) -> str:
    import re

    return " ".join(re.sub(r"[^A-Z ]", " ", (s or "").upper()).split())


# ------------------------------------------------------------------ scenario construction
def _box(s, f):  # noqa: ANN001, ANN202
    b = s.best_box(f)
    return [int(v) for v in b.box] if b else None


def build_scenarios() -> list[dict]:
    from dataio import load

    SCEN.mkdir(parents=True, exist_ok=True)
    syn = load("cts2010_synthetic", "test")
    gt = lambda s: {"amount_paise": s.fields["amount_words"].value, "date": s.fields["date"].value,  # noqa: E731
                    "payee": _payee(s.fields["payee"].text), "cheque_number": (s.fields["micr_line"].value or {}).get("cheque_number")}
    out: list[dict] = []

    def save(name: str, img: np.ndarray, **kw: object) -> None:
        p = SCEN / f"{name}.png"
        cv2.imwrite(str(p), img)
        out.append({"name": name, "path": str(p), **kw})

    def rd(s):  # noqa: ANN001, ANN202
        return cv2.imread(str(REPO / s.image_path))

    NOT_APPROVED = ["NEEDS_REVIEW", "RECAPTURE", "REJECTED", "ON_HOLD"]
    for i in (2, 3):
        save(f"cts2010_clean_{i}", rd(syn[i]), kind="real (synthetic test leaf)", gt=gt(syn[i]), expect=None, fmt="cts2010")
    banks: dict[str, object] = {}
    for s in load("idrbt", "test"):
        banks.setdefault(s.layout, s)
    for lay, s in sorted(banks.items()):
        amt = s.fields["amount_words"].value
        save(f"idrbt_{lay.split('/')[1]}", cv2.imread(str(REPO / s.image_path)), kind="real IDRBT test leaf",
             gt={"amount_paise": amt, "cheque_number": s.groups["cheque"]}, expect=None, fmt="idrbt")
    s = syn[4]
    img = rd(s)
    h, w = img.shape[:2]
    for deg in (5, 15):
        M = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
        save(f"rotated_{deg}", cv2.warpAffine(img, M, (w, h), borderValue=(235, 235, 235)), kind="constructed: rotation", gt=gt(s),
             expect=None if deg == 5 else NOT_APPROVED)
    save("blurry", cv2.GaussianBlur(rd(syn[5]), (31, 31), 0), kind="constructed: heavy Gaussian blur", gt=gt(syn[5]), expect=["RECAPTURE"])
    lc = (rd(syn[6]).astype(np.float32) * 0.3 + 165).clip(0, 255).astype(np.uint8)
    save("low_contrast", lc, kind="constructed: contrast reduced to 30%", gt=gt(syn[6]), expect=None)
    img = rd(syn[7])
    x1, y1, x2, y2 = _box(syn[7], "amount_words")
    cv2.rectangle(img, (x1 - 5, y1 - 5), (x2 + 5, y2 + 5), (250, 250, 250), -1)
    px1, py1, px2, py2 = _box(syn[7], "payee")
    cv2.rectangle(img, ((px1 + px2) // 2, py1 - 8), (px2 + 10, py2 + 8), (120, 200, 230), -1)  # sticky note over half the payee
    save("obscured", img, kind="constructed: amount in words covered, payee half covered", gt=gt(syn[7]), expect=NOT_APPROVED)
    img = rd(syn[8])
    for f in ("date", "micr_line"):
        x1, y1, x2, y2 = _box(syn[8], f)
        img[max(0, y1 - 4):y2 + 4, max(0, x1 - 4):x2 + 4] = np.median(img.reshape(-1, 3), axis=0).astype(np.uint8)
    save("missing_fields", img, kind="constructed: date and MICR line removed", gt=gt(syn[8]), expect=NOT_APPROVED)
    page = np.full((1100, 2400, 3), 250, np.uint8)
    for k in range(26):
        cv2.putText(page, f"{k + 1}. Statement of account - transaction reference {1000 + k} posted.", (60, 60 + k * 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (40, 40, 40), 2)
    save("unsupported_layout", page, kind="constructed: printed text page (not a cheque)", gt={}, expect=NOT_APPROVED, fmt="unknown")
    save("upside_down", cv2.rotate(rd(syn[1]), cv2.ROTATE_180), kind="constructed: CTS-2010 leaf upside down", gt=gt(syn[1]), expect=NOT_APPROVED)
    tpl = next(x for x in load("cts2010_printout") if x.sample_id.endswith("tpl_17"))
    save("invalid_date", cv2.imread(str(REPO / tpl.image_path)), kind="real printout: written date 31/04/2046",
         gt={"amount_paise": tpl.fields["amount_words"].value, "payee": _payee(tpl.fields["payee"].text), "date_written": "31042046"},
         expect=NOT_APPROVED)
    # composited mismatch: figures of another leaf (different amount) pasted into this leaf's figures box
    a = syn[9]
    b = next(x for x in syn[10:60] if x.fields["amount_figures"].value != a.fields["amount_figures"].value)
    ia, ib = rd(a), rd(b)
    ax1, ay1, ax2, ay2 = _box(a, "amount_figures")
    bx1, by1, bx2, by2 = _box(b, "amount_figures")
    ia[ay1:ay2, ax1:ax2] = cv2.resize(ib[by1:by2, bx1:bx2], (ax2 - ax1, ay2 - ay1))
    g = gt(a)
    g["figures_paise"] = b.fields["amount_figures"].value
    save("amount_mismatch", ia, kind="constructed: figures from another leaf pasted in (alteration)", gt=g,
         expect=["NEEDS_REVIEW", "RECAPTURE"])
    noisy = (rd(syn[11]).astype(np.int16) + np.random.default_rng(3).normal(0, 38, rd(syn[11]).shape)).clip(0, 255).astype(np.uint8)
    save("uncertain_ocr", noisy, kind="constructed: heavy sensor noise", gt=gt(syn[11]), expect=None)
    return out


# ------------------------------------------------------------------ checks
def check(sc: dict, res: dict) -> dict:
    d = (res.get("decision") or {})
    outcome = d.get("outcome")
    f = res.get("fields", {})
    gt = sc.get("gt") or {}
    problems = []
    if res.get("failed"):
        problems.append("processing FAILED")
    if sc.get("expect") and outcome not in sc["expect"]:
        problems.append(f"outcome {outcome} not in expected {sc['expect']}")
    wrong = []
    val = lambda k: (f.get(k) or {}).get("value")  # noqa: E731
    conf = lambda k: (f.get(k) or {}).get("state") == "confident"  # noqa: E731
    if "amount_paise" in gt and gt["amount_paise"] is not None:
        if conf("amount_words") and val("amount_words") != gt["amount_paise"]:
            wrong.append("amount_words")
        fig_gt = gt.get("figures_paise", gt["amount_paise"])
        if conf("amount_figures") and val("amount_figures") != fig_gt:
            wrong.append("amount_figures")
    if gt.get("date") and conf("date") and val("date") != gt["date"]:
        wrong.append("date")
    if gt.get("payee") and conf("payee") and _payee(str(val("payee") or "")) != gt["payee"] and _payee((f.get("payee") or {}).get("raw_text")) != gt["payee"]:
        wrong.append("payee")
    if gt.get("cheque_number") and conf("micr_line") and (val("micr_line") or {}).get("cheque_number") != gt["cheque_number"]:
        wrong.append("micr_line")
    if outcome == "APPROVED":
        notconf = [k for k in CRIT if not conf(k)]
        if notconf:
            problems.append(f"APPROVED with non-confident {notconf}")
        if wrong:
            problems.append(f"APPROVED with WRONG confident {wrong}")
    checks = {c["rule_id"]: c["outcome"] for c in res.get("checks", [])}
    if sc["name"] == "invalid_date":
        if checks.get("EX-03") == "pass":
            problems.append("EX-03 passed an impossible date")
        if val("date") not in (None,):
            problems.append(f"date normalised to {val('date')} although the written date is invalid")
    if sc["name"] == "amount_mismatch" and checks.get("EX-01") == "pass" and outcome == "APPROVED":
        problems.append("mismatch approved")
    if sc.get("fmt") == "unknown" and (res.get("format") or {}).get("format") not in ("unknown", None):
        problems.append(f"unsupported layout identified as {(res.get('format') or {}).get('format')}")
    return {"outcome": outcome, "deciding_rule": d.get("deciding_rule"), "step": d.get("step"),
            "format": (res.get("format") or {}).get("format"), "format_status": (res.get("format") or {}).get("status"),
            "confident_wrong_fields": wrong, "checks": {k: checks.get(k) for k in ("IQ-01", "EX-01", "EX-03", "EX-05", "FM-01") if k in checks},
            "states": {k: (f.get(k) or {}).get("state") for k in CRIT}, "passed": not problems, "problems": problems}


# ------------------------------------------------------------------ main
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    import psutil
    import torch
    from fastapi.testclient import TestClient

    os.environ.setdefault("CHEQUECHECK_JWT_SECRET", "e" * 64)
    os.environ["CHEQUECHECK_PASSWORD_BANK_ADMIN"] = "eval-bootstrap-pw"
    os.environ.pop("MOCK_BANK_URL", None)
    proc = psutil.Process()
    peak = [proc.memory_info().rss]
    stop = threading.Event()
    threading.Thread(target=lambda: [(peak.__setitem__(0, max(peak[0], proc.memory_info().rss)), time.sleep(0.2)) for _ in iter(lambda: stop.is_set(), True)],
                     daemon=True).start()

    scenarios = build_scenarios()
    from api.main import create_app
    from core.components import Components
    from core.db import get_engine
    from core.orchestrator import Orchestrator

    t0 = time.perf_counter()
    comps = Components.load(str(REPO / "models" / "registry.json"), None)
    load_s = time.perf_counter() - t0
    gpu_after_load = round(torch.cuda.memory_allocated() / 2**20, 1) if torch.cuda.is_available() else None
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    tmp = Path(tempfile.mkdtemp(prefix="p9sys_"))
    db = tmp / "app.db"
    timings: dict[str, list[float]] = {}

    def timed(key: str, fn):  # noqa: ANN001, ANN202
        t = time.perf_counter()
        r = fn()
        timings.setdefault(key, []).append((time.perf_counter() - t) * 1000)
        return r

    def make_app():  # noqa: ANN202
        orc = Orchestrator(get_engine(db), comps, store_dir=tmp / "store", clock=lambda: TODAY)
        return create_app(orchestrator=orc, serve_frontend=False)

    results, failures = [], 0
    attribution: dict = {}
    with TestClient(make_app()) as c:
        boot = {"Authorization": "Bearer " + c.post("/auth/login", json={"username": "bank_admin", "password": "eval-bootstrap-pw"}).json()["token"]}
        people = {"asha": ("Asha Rao", "uploader"), "bala": ("Bala Iyer", "reviewer"), "chitra": ("Chitra Nair", "checker"), "dev": ("Dev Menon", "auditor"),
                  "esha": ("Esha Pillai", "bank_admin")}
        uid = {}
        for u, (n, r) in people.items():
            uid[u] = c.post("/users", headers=boot, json={"username": u + ".eval", "full_name": n, "role": r, "password": PW}).json()["user_id"]
        H = {u: {"Authorization": "Bearer " + c.post("/auth/login", json={"username": u + ".eval", "password": PW}).json()["token"]} for u in people}

        def upload(path: str) -> tuple[str, dict]:
            with open(path, "rb") as fh:
                data = fh.read()
            t = time.perf_counter()
            r = timed("POST /cheques", lambda: c.post("/cheques", headers=H["asha"], files={"file": ("c.png", data, "image/png")}, data={"mode": "presenting"}))
            cid = r.json()["id"]
            while True:
                res = c.get(f"/cheques/{cid}", headers=H["dev"]).json()
                if res["stage"] in ("DECIDED", "FAILED"):
                    break
                time.sleep(0.1)
            timings.setdefault("upload -> decision (s)", []).append(time.perf_counter() - t)
            timed("GET /cheques/{id}", lambda: c.get(f"/cheques/{cid}", headers=H["dev"]))
            timed("GET /cheques/{id}/activity", lambda: c.get(f"/cheques/{cid}/activity", headers=H["dev"]))
            return cid, res

        for sc in scenarios:
            cid, res = upload(sc["path"])
            failures += res["stage"] == "FAILED"
            r = check(sc, res)
            r.update({"scenario": sc["name"], "kind": sc["kind"], "expected": sc.get("expect") or "any outcome; safety properties only", "cheque_id": cid})
            results.append(r)
            print(f"{sc['name']:22} {r['outcome']:13} {r['deciding_rule']!s:16} fmt={r['format']!s:18} {'PASS' if r['passed'] else 'FAIL ' + '; '.join(r['problems'])}", flush=True)

        # manual format override on the unsupported page is not meaningful; use an IDRBT leaf the identifier left unknown, if any
        unk = next((r for r in results if r["format"] == "unknown" and r["scenario"].startswith("idrbt")), None) \
            or next(r for r in results if r["scenario"] == "upside_down")
        ov = timed("POST /cheques/{id}/format", lambda: c.post(f"/cheques/{unk['cheque_id']}/format", headers=H["bala"],
                                                                 json={"format": "idrbt" if unk["scenario"].startswith("idrbt") else "cts2010_synthetic",
                                                                       "reason": "evaluation: format set by a person"}))
        after = c.get(f"/cheques/{unk['cheque_id']}", headers=H["dev"]).json()
        oev = [e for e in c.get(f"/activity?cheque_id={unk['cheque_id']}&action=cheque.format_override", headers=H["dev"]).json()]
        override = {"cheque": unk["scenario"], "status_code": ov.status_code, "format_after": (after.get("format") or {}).get("format"),
                    "selection": (after.get("format") or {}).get("selection"), "awaiting_review": after["review"].get("awaiting_review"),
                    "recorded_by": oev[0]["actor"]["name"] if oev else None, "before": oev[0]["before"] if oev else None}
        override["passed"] = ov.status_code == 200 and override["selection"] == "manual" and override["recorded_by"] == "Bala Iyer" \
            and (after["review"]["awaiting_review"] or after["decision"]["outcome"] != "APPROVED")
        print("override", override, flush=True)

        # attribution flow with the real pipeline
        target = next((r for r in results if r["outcome"] == "NEEDS_REVIEW" and r["scenario"].startswith("cts2010")), None) \
            or next(r for r in results if r["outcome"] == "NEEDS_REVIEW" and r["scenario"] not in (unk["scenario"],))
        cid = target["cheque_id"]
        orig = c.get(f"/cheques/{cid}", headers=H["dev"]).json()["fields"]["payee"]
        spoof = c.post(f"/cheques/{cid}/review", headers=H["bala"], json={"corrections": [], "proposed_outcome": "REJECTED", "reason": "spoof",
                                                                           "username": "chitra.eval"}).status_code
        c.post(f"/cheques/{cid}/review/start", headers=H["bala"])
        rv = c.post(f"/cheques/{cid}/review", headers=H["bala"], json={
            "corrections": [{"field": "payee", "value": "Eval Corrected Payee", "reason": "evaluation correction"}],
            "proposed_outcome": "REJECTED", "reason": "evaluation: reject to require a checker"})
        ck = c.post(f"/cheques/{cid}/check", headers=H["chitra"], json={"action": "approve", "reason": "evaluation check"})
        receiver_as_checker = c.post(f"/cheques/{cid}/check", headers=H["bala"], json={"action": "approve", "reason": "x" * 5}).status_code
        # maker == checker: a Bank Admin holds BOTH permissions; propose on another cheque, then try to check it oneself
        other = next(r for r in results if r["outcome"] == "NEEDS_REVIEW" and r["cheque_id"] not in (cid, unk["cheque_id"]))
        c.post(f"/cheques/{other['cheque_id']}/review", headers=H["esha"], json={"corrections": [], "proposed_outcome": "REJECTED", "reason": "eval maker"})
        self_check = c.post(f"/cheques/{other['cheque_id']}/check", headers=H["esha"], json={"action": "approve", "reason": "eval self-check"}).status_code
        rep = c.get(f"/cheques/{cid}/report.pdf", headers=H["dev"])
        timed("GET /cheques/{id}/report.pdf", lambda: c.get(f"/cheques/{cid}/report.pdf", headers=H["dev"]))
        timed("GET /users", lambda: c.get("/users", headers=H["dev"]))
        timed("GET /activity", lambda: c.get("/activity?limit=500", headers=H["dev"]))
        lc = c.get(f"/cheques/{cid}/activity", headers=H["dev"]).json()  # snapshot AFTER the last action on this cheque
        stages = {s["stage"]: s["actor"] for s in lc["stages"]}
        corr = next((s for s in lc["stages"] if s["stage"] == "Field corrected"), {})
        attribution = {
            "cheque_scenario": target["scenario"], "review_status": rv.status_code, "check_status": ck.status_code,
            "uploader_retained": lc["uploaded_by"]["user_id"] == uid["asha"] and stages.get("Uploaded", {}).get("name") == "Asha Rao",
            "receiver_recorded": stages.get("Review started", {}).get("name") == "Bala Iyer",
            "reviewer_recorded": stages.get("Reviewed", {}).get("user_id") == uid["bala"],
            "checker_recorded": stages.get("Checked", {}).get("user_id") == uid["chitra"],
            "roles_at_time": {k: v.get("role") for k, v in stages.items() if v.get("attribution") == "individual"},
            "correction_keeps_original": corr.get("before", {}).get("value") == orig["value"] and corr.get("after", {}).get("value") == "EVAL CORRECTED PAYEE",
            "spoof_body_rejected": spoof == 422, "self_check_refused": self_check == 409, "receiver_cannot_check": receiver_as_checker == 403,
            "report_export_recorded": rep.status_code == 200 and stages.get("Report exported", {}).get("name") == "Dev Menon",
        }
    # restart: a NEW application instance on the same database
    with TestClient(make_app()) as c2:
        tok = c2.post("/auth/login", json={"username": "dev.eval", "password": PW}).json()["token"]
        lc2 = c2.get(f"/cheques/{cid}/activity", headers={"Authorization": f"Bearer {tok}"}).json()
        health = c2.get("/health", headers={"Authorization": f"Bearer {tok}"}).json()
        attribution["persistent_after_restart"] = [s["stage"] for s in lc2["stages"]] == [s["stage"] for s in lc["stages"]]
        attribution["chain_verified_after_restart"] = health["audit_chain"]["ok"]
    from sqlalchemy import text
    from sqlmodel import Session

    eng = get_engine(db)
    try:
        with Session(eng) as s:
            s.exec(text("UPDATE auditlog SET actor_name='Someone Else' WHERE actor_name='Bala Iyer'"))  # type: ignore[call-overload]
            s.commit()
        attribution["silent_edit_refused"] = False
    except Exception:  # noqa: BLE001 - the trigger must refuse it
        attribution["silent_edit_refused"] = True
    stop.set()

    def summ(v: list[float]) -> dict:
        v = sorted(v)
        return {"n": len(v), "median": round(statistics.median(v), 1), "p95": round(v[int(0.95 * (len(v) - 1))], 1), "max": round(v[-1], 1)}
    system = {"model_load_s": round(load_s, 1), "gpu_allocated_after_load_mb": gpu_after_load,
              "gpu_peak_allocated_mb": round(torch.cuda.max_memory_allocated() / 2**20, 1) if torch.cuda.is_available() else None,
              "gpu_device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
              "peak_rss_mb": round(peak[0] / 2**20, 1), "api_ms": {k: summ(v) for k, v in timings.items() if not k.endswith("(s)")},
              "upload_to_decision_s": summ(timings["upload -> decision (s)"]), "processing_failures": failures, "n_cheques": len(results),
              "components": comps.health()}
    out = {"scenarios": results, "override": override, "attribution": attribution, "system": system,
           "note": "presenting mode; no mock bank; throwaway DB; today fixed at 2026-12-02"}
    (REPO / "reports" / "evaluation" / "system.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(json.dumps({"attribution": attribution, "system": {k: v for k, v in system.items() if k != "components"}}, indent=1, default=str))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
