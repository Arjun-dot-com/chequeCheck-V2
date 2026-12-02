"""Phase 10: the real application in the Space's CPU-only mode, on THIS machine (not the Space's hardware).

    venv\\Scripts\\python -m eval.p10_cpu_check      -> reports/evaluation/cpu_mode.json

Disables CUDA exactly like deploy/hf_space/hf_app.py, then measures through the real API (throwaway DB): component
load time, upload -> decision time for CTS-2010 / IDRBT / a large image, three concurrent uploads, peak RAM, CPU
use, and temporary-file cleanup. The Space's CPU differs from this machine, so these numbers are a lower bound on
what users wait there plus the Space's cold start; they are not Space measurements.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = ""
import torch  # noqa: E402

torch.cuda.is_available = lambda: False  # same as hf_app.py

REPO = Path(__file__).resolve().parents[1]
PW = "cpu-check-pass-1"


def main() -> None:
    import cv2
    import psutil
    from fastapi.testclient import TestClient

    from api.main import create_app
    from core.components import Components
    from core.db import get_engine
    from core.orchestrator import Orchestrator
    from dataio import load

    sys.stdout.reconfigure(encoding="utf-8")
    os.environ.setdefault("CHEQUECHECK_JWT_SECRET", "c" * 64)
    os.environ["CHEQUECHECK_PASSWORD_BANK_ADMIN"] = "cpu-bootstrap-pw"
    os.environ.pop("MOCK_BANK_URL", None)
    proc = psutil.Process()
    peak, cpu = [proc.memory_info().rss], []
    stop = threading.Event()

    def sample() -> None:
        proc.cpu_percent(None)
        while not stop.is_set():
            peak[0] = max(peak[0], proc.memory_info().rss)
            cpu.append(proc.cpu_percent(None) / psutil.cpu_count())
            time.sleep(0.5)
    threading.Thread(target=sample, daemon=True).start()
    tmp_before = len(list(Path(tempfile.gettempdir()).glob("tmp*")))

    t0 = time.perf_counter()
    comps = Components.load(str(REPO / "models" / "registry.json"), None)
    load_s = time.perf_counter() - t0
    tmp = Path(tempfile.mkdtemp(prefix="p10cpu_"))
    orc = Orchestrator(get_engine(tmp / "app.db"), comps, store_dir=tmp / "store", clock=lambda: dt.date(2026, 12, 2))
    imgs = {}
    syn = load("cts2010_synthetic", "test")
    imgs["cts2010_a"] = cv2.imread(str(REPO / syn[20].image_path))
    imgs["cts2010_b"] = cv2.imread(str(REPO / syn[21].image_path))
    idr = load("idrbt", "test")
    if idr:
        imgs["idrbt"] = cv2.imread(str(REPO / idr[0].image_path))
    big = cv2.resize(imgs["cts2010_a"], None, fx=3.6, fy=3.6, interpolation=cv2.INTER_CUBIC)  # ~6000 px wide
    enc = {k: cv2.imencode(".jpg", v, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes() for k, v in imgs.items()}
    enc["large_6000px"] = cv2.imencode(".jpg", big, [cv2.IMWRITE_JPEG_QUALITY, 97])[1].tobytes()
    res: dict = {"single": {}, "concurrent": {}}
    with TestClient(create_app(orchestrator=orc, serve_frontend=False)) as c:
        boot = {"Authorization": "Bearer " + c.post("/auth/login", json={"username": "bank_admin", "password": "cpu-bootstrap-pw"}).json()["token"]}
        c.post("/users", headers=boot, json={"username": "cpu.tester", "full_name": "CPU Tester", "role": "uploader", "password": PW})
        h = {"Authorization": "Bearer " + c.post("/auth/login", json={"username": "cpu.tester", "password": PW}).json()["token"]}

        def run(name: str, data: bytes) -> dict:
            t = time.perf_counter()
            r = c.post("/cheques", headers=h, files={"file": (f"{name}.jpg", data, "image/jpeg")}, data={"mode": "presenting"})
            post_ms = (time.perf_counter() - t) * 1000
            cid = r.json()["id"]
            while True:
                x = c.get(f"/cheques/{cid}", headers=boot).json()
                if x["stage"] in ("DECIDED", "FAILED"):
                    break
                time.sleep(0.2)
            return {"bytes": len(data), "post_ms": round(post_ms, 1), "upload_to_decision_s": round(time.perf_counter() - t, 2),
                    "stage": x["stage"], "outcome": (x.get("decision") or {}).get("outcome")}

        for k, v in enc.items():
            res["single"][k] = run(k, v)
            print(k, res["single"][k], flush=True)
        out: dict[str, dict] = {}
        t = time.perf_counter()
        th = [threading.Thread(target=lambda k=k: out.__setitem__(k, run(k, enc["cts2010_b"]))) for k in ("c1", "c2", "c3")]
        [x.start() for x in th]
        [x.join() for x in th]
        res["concurrent"] = {"n": 3, "wall_s": round(time.perf_counter() - t, 2), "each": out,
                             "note": "one worker processes cheques in order; later uploads wait in the queue"}
        print("concurrent", res["concurrent"], flush=True)
    stop.set()
    tmp_after = len(list(Path(tempfile.gettempdir()).glob("tmp*")))
    report = {"environment": {"machine": platform.processor(), "cpus": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
                              "os": platform.platform(), "cuda": "disabled (as on the Space)"},
              "component_load_s": round(load_s, 1), "peak_rss_mb": round(peak[0] / 2**20), "mean_cpu_percent_of_machine": round(statistics.mean(cpu), 1) if cpu else None,
              "temp_files_left_behind": tmp_after - tmp_before, **res,
              "components": {k: v["ready"] for k, v in comps.health().items()}}
    (REPO / "reports" / "evaluation" / "cpu_mode.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("single", "concurrent")}, indent=1))


if __name__ == "__main__":
    main()
