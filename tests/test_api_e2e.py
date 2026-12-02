"""API + orchestrator end-to-end with a fake extractor and the real mock-bank app (in-process HTTP).

Covers: 202 submit, stage machine to DECIDED, full result, SSE events, health, replay diff,
upload limits with generic errors, maker-checker review, both modes, and the acceptance case
"words != figures is REJECTED only when both fields are confident, else NEEDS_REVIEW".
"""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.bank_client import BankClient
from core.components import ComponentStatus
from core.db import get_engine
from core.orchestrator import Orchestrator
from cv_core.extraction import ExtractionResult
from cv_core.readers.base import ReadResult
from mock_bank.app import create_app as create_bank
from mock_bank.seed import seed

ACC, CHQ = "123456789012", "000105"


def rr(field: str, value: object, state: str = "confident", conf: float | None = 0.97) -> ReadResult:
    return ReadResult(field=field, state=state, value_normalised=value, raw_text=str(value), confidence=conf,  # type: ignore[arg-type]
                      calibration="synthetic_only",
                      provenance=[{"step": "detect", "source": "detector", "box": [0, 0, 10, 10], "crop_sha256": "0" * 64}])


def good_fields(words: int = 7_500_000, figures: int = 7_500_000, words_state: str = "confident",
                figures_state: str = "confident") -> dict[str, ReadResult]:
    return {
        "payee": rr("payee", "ANITA TRADERS"), "amount_words": rr("amount_words", words, words_state),
        "amount_figures": rr("amount_figures", figures, figures_state), "date": rr("date", "2026-11-20"),
        "ifsc": rr("ifsc", "XKLB0123456"), "account_number": rr("account_number", ACC), "bank_block": rr("bank_block", "Kaveri"),
        "micr_line": rr("micr_line", {"cheque_number": CHQ, "micr_code": "400701002", "bank_code": "701", "layout": "synthetic_v1",
                                      "account_short": ACC[-6:], "txn_code": "10"}),
        "signature": ReadResult(field="signature", state="unsupported",
                                provenance=[{"step": "detect", "source": "detector"}], reasons=["assessed by SG-01"]),
    }


# A plausible CTS-2010 arrangement (Phase 7 CT-01 checks relative positions of detector boxes)
FAKE_BOXES = {"bank_block": [150, 40, 700, 140], "ifsc": [150, 140, 400, 170], "date": [1250, 80, 1580, 140],
              "payee": [100, 200, 900, 260], "amount_words": [100, 300, 1100, 360], "amount_figures": [1300, 320, 1550, 380],
              "account_number": [150, 420, 500, 460], "signature": [1150, 500, 1500, 620], "micr_line": [350, 650, 1150, 710]}


class FakeIdentifier:
    """Identifies every upload as a CTS-2010 (synthetic bank) leaf."""

    def identify(self, img: np.ndarray):  # noqa: ANN201, ARG002
        from cv_core.formats.identify import FormatResult

        return FormatResult(format="cts2010_synthetic", status="identified", layout="cts2010_synthetic/kaveri_lantern_bank",
                            similarity=0.9, margin=0.5, index_version="test", reasons=["fake"])


class FakeExtractor:
    def __init__(self) -> None:
        self.fields = good_fields()
        self.calls = 0

    def extract(self, img: np.ndarray, data: bytes | None = None, reference_date: dt.date | None = None) -> ExtractionResult:
        self.calls += 1
        return ExtractionResult(input_sha256="x" * 64, image_size=(img.shape[1], img.shape[0]), preprocessing=[],
                                fields={k: v.model_copy(deep=True) for k, v in self.fields.items()},
                                detections={k: {"source": "detector", "confidence": 0.9, "box": FAKE_BOXES.get(k, [1, 2, 3, 4]),
                                                "box_in_original": FAKE_BOXES.get(k, [1, 2, 3, 4])} for k in self.fields},
                                timings_ms={"total": 1.0}, versions={"readers_config": "fake"})


class FakeComponents:
    def __init__(self, bank: BankClient | None) -> None:
        self.extractor = FakeExtractor()
        self.format_identifier = FakeIdentifier()  # Phase 7: approval needs an established format
        self.bank = bank
        self.status = {"detector": ComponentStatus(ready=True, detail="fake"), "htr": ComponentStatus(ready=True, detail="fake"),
                       "printed": ComponentStatus(ready=True, detail="fake"), "micr": ComponentStatus(ready=True, detail="fake"),
                       "signature": ComponentStatus(ready=False, detail="unavailable: Phase 5")}

    def health(self) -> dict:
        out = {k: v.model_dump() for k, v in self.status.items()}
        out["mock_bank"] = {"ready": self.bank is not None and self.bank.ping()[0], "detail": "test"}
        return out

    def versions(self) -> dict:
        return {"detector": "fake@0", "thresholds": "fake"}


def _png(w: int = 1600, h: int = 729) -> bytes:
    rng = np.random.default_rng(1)
    img = np.full((h, w, 3), 240, np.uint8)
    for _ in range(60):  # some texture so IQ-01 (blur) passes
        x, y = int(rng.integers(0, w - 200)), int(rng.integers(0, h - 30))
        cv2.putText(img, "Rupees One Lakh", (x, y + 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (30, 30, 30), 2)
    return cv2.imencode(".png", img)[1].tobytes()


ROLES = ("uploader", "reviewer", "checker", "bank_admin", "auditor")


def set_role_passwords(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHEQUECHECK_JWT_SECRET", "t" * 64)
    for r in ROLES:
        monkeypatch.setenv(f"CHEQUECHECK_PASSWORD_{r.upper()}", f"pw-{r}")


def login(client: TestClient, role: str) -> dict[str, str]:
    r = client.post("/auth/login", json={"username": role, "password": f"pw-{role}"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    set_role_passwords(monkeypatch)
    seed_json = tmp_path / "bank_seed.json"
    seed_json.write_text(json.dumps({"version": "x", "generator_config_version": "x", "cheques": [], "accounts": [{
        "account_id": "a1", "split": "test", "account_number": ACC, "account_type": "savings", "ifsc": "XKLB0123456",
        "micr_code": "400701002", "bank_name": "Kaveri Lantern Bank", "branch": "MG Road, Pune", "holders": ["Ravi Kumar"],
        "signing_rule": "any_one", "cheque_book_start": "000100", "cheque_book_end": "000149", "balance_paise": 10_00_000 * 100,
        "status": "active", "signatories": [],
        "positive_pay": [{"cheque_number": CHQ, "amount_paise": 7_500_000, "payee": "Anita Traders", "date_iso": "2026-11-20"}],
    }]}), encoding="utf-8")
    seed(seed_json, tmp_path / "bank.db")
    bank = BankClient("http://bank")
    bank.client = TestClient(create_bank(str(tmp_path / "bank.db")))
    comps = FakeComponents(bank)
    orc = Orchestrator(get_engine(tmp_path / "app.db"), comps, store_dir=tmp_path / "store", clock=lambda: dt.date(2026, 11, 25))
    app = create_app(orchestrator=orc, serve_frontend=False)
    with TestClient(app) as client:
        client.headers.update(login(client, "bank_admin"))  # bank_admin holds every permission
        yield client, orc, comps


def _wait(client: TestClient, cid: str, timeout: float = 20.0) -> dict:
    t = time.time()
    while time.time() - t < timeout:
        r = client.get(f"/cheques/{cid}").json()
        if r["stage"] in ("DECIDED", "FAILED"):
            return r
        time.sleep(0.05)
    raise AssertionError("timeout")


def _submit(client: TestClient, mode: str, data: bytes | None = None, name: str = "c.png"):  # noqa: ANN202
    return client.post("/cheques", files={"file": (name, data or _png(), "image/png")}, data={"mode": mode})


def test_presenting_mode_approves_when_everything_confident(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    r = _submit(client, "presenting")
    assert r.status_code == 202
    res = _wait(client, r.json()["id"])
    assert res["decision"]["outcome"] == "APPROVED", res["decision"]
    assert res["image"]["width"] == 1600 and res["fields"]["payee"]["box"] == FAKE_BOXES["payee"]
    outcomes = {c["rule_id"]: c["outcome"] for c in res["checks"]}
    assert all(outcomes[r] == "not_applicable" for r in ("AC-01", "AC-04", "SG-01"))
    assert res["risk"]["calibrated"] is False


def test_paying_mode_needs_review_until_signature_verifier_exists(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    res = _wait(client, _submit(client, "paying").json()["id"])
    outcomes = {c["rule_id"]: c["outcome"] for c in res["checks"]}
    assert outcomes["AC-01"] == outcomes["AC-02"] == outcomes["AC-04"] == outcomes["AC-05"] == outcomes["AC-06"] == "pass"
    assert outcomes["SG-01"] == "not_checked"
    assert res["decision"]["outcome"] == "NEEDS_REVIEW" and any("SG-01" in x for x in res["decision"]["reasons"])
    assert res["decision"]["versions"]["rules"] and res["decision"]["versions"]["pipeline"]


@pytest.mark.parametrize("words_state,figures_state,expected", [  # rules-1.2: mismatches always go to review
    ("confident", "confident", "NEEDS_REVIEW"), ("uncertain", "confident", "NEEDS_REVIEW"), ("confident", "uncertain", "NEEDS_REVIEW")])
def test_words_figures_mismatch(env, words_state: str, figures_state: str, expected: str) -> None:  # noqa: ANN001
    client, orc, comps = env
    comps.extractor.fields = good_fields(words=1_00_000 * 100, figures=75_000 * 100, words_state=words_state, figures_state=figures_state)
    for mode in ("presenting", "paying"):
        res = _wait(client, _submit(client, mode).json()["id"])
        assert res["decision"]["outcome"] == expected, (mode, res["decision"])
        ex01 = next(c for c in res["checks"] if c["rule_id"] == "EX-01")
        assert ex01["outcome"] == "fail_unverified" and res["decision"]["deciding_rule"] == "EX-01"


def test_sse_events_health_replay_and_idempotent_retry(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    sub = _submit(client, "presenting").json()
    cid = sub["id"]
    _wait(client, cid)
    assert client.get(f"/cheques/{cid}/events", params={"token": "bad"}).status_code == 401
    body = client.get(f"/cheques/{cid}/events", params={"token": sub["events_token"]}).text
    stages = [json.loads(line[6:])["stage"] for line in body.splitlines() if line.startswith("data: ") and '"at"' in line]
    assert stages == ["RECEIVED", "QUALITY_OK", "PREPROCESSED", "DETECTED", "EXTRACTED", "VALIDATED", "DECIDED"]
    h = client.get("/health").json()
    assert h["components"]["signature"]["ready"] is False and "signature" in h["degraded"] and h["audit_chain"]["ok"]
    calls = comps.extractor.calls
    orc.run(cid)  # retry of a decided cheque is a no-op
    assert comps.extractor.calls == calls
    comps.extractor.fields["payee"] = rr("payee", "SOMEONE ELSE", "uncertain", 0.4)
    diff = client.post(f"/cheques/{cid}/replay").json()
    assert diff["run"] == 1 and diff["decision"] == {"before": "APPROVED", "after": "NEEDS_REVIEW"}
    assert "payee" in diff["fields_changed"]
    assert client.get(f"/cheques/{cid}").json()["decision"]["outcome"] == "APPROVED"  # original untouched
    assert client.get("/health").json()["audit_chain"]["ok"]


def test_duplicate_presentment_after_paid(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    from core.db import Cheque
    from sqlmodel import Session

    cid = _submit(client, "paying").json()["id"]
    _wait(client, cid)
    # simulate the paying bank having paid it (P5 would approve): record a presentation directly
    assert comps.bank.record_presentation(ACC, CHQ, cid)
    res2 = _wait(client, _submit(client, "paying").json()["id"])
    out = {c["rule_id"]: c["outcome"] for c in res2["checks"]}
    assert out["AC-06"] == "fail_verified" and res2["decision"]["outcome"] == "REJECTED"
    with Session(orc.engine) as s:  # the original cheque's own presentation never counts against itself
        assert s.get(Cheque, cid) is not None
    assert comps.bank.cheque_status(ACC, CHQ, exclude_ref=cid).data["presented_before"] is False


def test_bank_down_degrades_only_account_checks(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    comps.bank = BankClient("http://127.0.0.1:9", timeout_s=0.2)
    res = _wait(client, _submit(client, "paying").json()["id"])
    out = {c["rule_id"]: c for c in res["checks"]}
    assert out["AC-01"]["outcome"] == "not_checked" and "component_unavailable" in out["AC-01"]["reason"]
    assert out["EX-01"]["outcome"] == "pass"
    assert res["decision"]["outcome"] == "NEEDS_REVIEW"


def test_upload_limits_and_generic_errors(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    assert _submit(client, "presenting", b"x" * (10 * 1024 * 1024 + 1)).status_code == 413
    r = _submit(client, "presenting", b"not an image at all", "c.png")
    assert r.status_code == 400 and r.json()["detail"] == "unsupported file type"
    assert _submit(client, "sideways").status_code == 400
    assert client.get("/cheques/nope").status_code == 404


def test_pdf_first_page(env) -> None:  # noqa: ANN001
    import pymupdf

    client, orc, comps = env
    png = _png()
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page(width=572, height=260)
        page.insert_image(page.rect, stream=png)
    pdf = doc.tobytes()
    res = _wait(client, _submit(client, "presenting", pdf, "c.pdf").json()["id"])
    assert res["decision"]["outcome"] == "APPROVED" and res["image"]["width"] > 1000


def test_recapture_on_blurry_image(env) -> None:  # noqa: ANN001
    client, orc, comps = env
    flat = cv2.imencode(".png", np.full((729, 1600, 3), 200, np.uint8))[1].tobytes()
    res = _wait(client, _submit(client, "presenting", flat).json()["id"])
    assert res["decision"]["outcome"] == "RECAPTURE" and comps.extractor.calls == 0
