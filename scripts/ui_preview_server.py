r"""UI PREVIEW SERVER — for trying the redesigned frontend WITHOUT loading the ML models.

Runs the REAL FastAPI app, orchestrator, rules engine, review service, audit chain and mock bank, but with a FAKE
extractor that cycles through canned readings (approve / uncertain words / words!=figures / uncertain payee) so every
decision path appears. Uses a throwaway directory for the DB and image store; never touches data/app.db.
Users: uploader, reviewer, checker, bank_admin, auditor — password "pw-<username>" (preview only).

Usage (repo root, after `cd frontend; npm run build`):
    venv\Scripts\python scripts\ui_preview_server.py data\ui_preview      # then open http://127.0.0.1:8765/
"""
import datetime as dt
import itertools
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())
tmp = Path(sys.argv[1]); tmp.mkdir(parents=True, exist_ok=True)
os.environ["CHEQUECHECK_JWT_SECRET"] = "t" * 64
for r in ("uploader", "reviewer", "checker", "bank_admin", "auditor"):
    os.environ[f"CHEQUECHECK_PASSWORD_{r.upper()}"] = f"pw-{r}"

import uvicorn  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.main import create_app  # noqa: E402
from core.bank_client import BankClient  # noqa: E402
from core.components import ComponentStatus  # noqa: E402
from core.db import get_engine  # noqa: E402
from core.orchestrator import Orchestrator  # noqa: E402
from cv_core.extraction import ExtractionResult  # noqa: E402
from cv_core.readers.base import ReadResult  # noqa: E402
from mock_bank.app import create_app as create_bank  # noqa: E402
from mock_bank.seed import seed  # noqa: E402

ACC, CHQ = "123456789012", "000105"
BOXES = {"bank_block": (0.04, 0.05, 0.40, 0.18), "date": (0.70, 0.06, 0.96, 0.14), "payee": (0.08, 0.22, 0.80, 0.32),
         "amount_words": (0.08, 0.34, 0.68, 0.46), "amount_figures": (0.72, 0.36, 0.96, 0.46), "ifsc": (0.04, 0.18, 0.30, 0.22),
         "account_number": (0.08, 0.52, 0.40, 0.60), "signature": (0.66, 0.60, 0.96, 0.80), "micr_line": (0.10, 0.86, 0.90, 0.96)}


def rr(field, value, state="confident", conf=0.97):
    return ReadResult(field=field, state=state, value_normalised=value, raw_text=str(value), confidence=conf,
                      calibration="synthetic_only", model_ids=[f"fake-{field}@0"],
                      candidates=[{"text": str(value), "score": conf}] if conf else [],
                      provenance=[{"step": "detect", "source": "detector", "detector_confidence": 0.91, "crop_sha256": "0" * 64},
                                  {"step": "read", "method": "fake"}])


SCENARIOS = itertools.cycle(["ok", "words_uncertain", "mismatch_conf", "payee_uncertain", "ok"])


class FakeExtractor:
    def extract(self, img, data=None, reference_date=None):
        sc = next(SCENARIOS)
        words = 12_500_000 if sc == "mismatch_conf" else 7_500_000
        f = {
            "payee": rr("payee", "ANITA TRADERS", "uncertain" if sc == "payee_uncertain" else "confident", 0.62 if sc == "payee_uncertain" else 0.96),
            "amount_words": rr("amount_words", words, "uncertain" if sc == "words_uncertain" else "confident", 0.55 if sc == "words_uncertain" else 0.93),
            "amount_figures": rr("amount_figures", 7_500_000), "date": rr("date", "2026-11-20"),
            "ifsc": rr("ifsc", "XKLB0123456"), "account_number": rr("account_number", ACC), "bank_block": rr("bank_block", "Kaveri"),
            "micr_line": rr("micr_line", {"cheque_number": CHQ, "micr_code": "400701002", "bank_code": "701", "layout": "synthetic_v1",
                                          "account_short": ACC[-6:], "txn_code": "10"}),
            "signature": ReadResult(field="signature", state="unsupported", provenance=[{"step": "detect", "source": "detector"}], reasons=["assessed by SG-01"]),
        }
        h, w = img.shape[:2]
        dets = {k: {"source": "template_fallback" if k == "bank_block" else "detector", "confidence": 0.9,
                    "box": [int(b[0] * w), int(b[1] * h), int(b[2] * w), int(b[3] * h)]} for k, b in BOXES.items()}
        return ExtractionResult(input_sha256="x" * 64, image_size=(w, h), preprocessing=[], fields=f, detections=dets,
                                timings_ms={"total": 1.0}, versions={"readers_config": "fake"})


class FakeComponents:
    def __init__(self, bank):
        self.extractor = FakeExtractor()
        self.bank = bank
        self.status = {"detector": ComponentStatus(ready=True, detail="fake"), "htr": ComponentStatus(ready=True, detail="fake"),
                       "printed": ComponentStatus(ready=True, detail="fake"), "micr": ComponentStatus(ready=True, detail="fake"),
                       "signature": ComponentStatus(ready=False, detail="unavailable in UI test server")}

    def health(self):
        out = {k: v.model_dump() for k, v in self.status.items()}
        out["mock_bank"] = {"ready": True, "detail": "in-process"}
        return out

    def versions(self):
        return {"detector": "fake@0", "thresholds": "fake"}


seed_json = tmp / "bank_seed.json"
seed_json.write_text(json.dumps({"version": "x", "generator_config_version": "x", "cheques": [], "accounts": [{
    "account_id": "a1", "split": "test", "account_number": ACC, "account_type": "savings", "ifsc": "XKLB0123456",
    "micr_code": "400701002", "bank_name": "Kaveri Lantern Bank", "branch": "MG Road, Pune", "holders": ["Ravi Kumar"],
    "signing_rule": "any_one", "cheque_book_start": "000100", "cheque_book_end": "000149", "balance_paise": 10_00_000 * 100,
    "status": "active", "signatories": [],
    "positive_pay": [{"cheque_number": CHQ, "amount_paise": 7_500_000, "payee": "Anita Traders", "date_iso": "2026-11-20"}]}]}), encoding="utf-8")
if not (tmp / "bank.db").exists():
    seed(seed_json, tmp / "bank.db")
bank = BankClient("http://bank")
bank.client = TestClient(create_bank(str(tmp / "bank.db")))
orc = Orchestrator(get_engine(tmp / "app.db"), FakeComponents(bank), store_dir=tmp / "store", clock=lambda: dt.date(2026, 11, 25))
app = create_app(orchestrator=orc)
uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8765")), log_level="warning")
