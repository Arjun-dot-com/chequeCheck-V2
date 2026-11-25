"""Phase 6 API: role restrictions (server-side), review with corrections, maker-checker, audit, PDF report."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.bank_client import BankClient
from core.db import get_engine
from core.orchestrator import Orchestrator
from mock_bank.app import create_app as create_bank
from mock_bank.seed import seed
from tests.test_api_e2e import ACC, CHQ, FakeComponents, _png, _wait, good_fields, login, rr, set_role_passwords

ROLES = ("uploader", "reviewer", "checker", "bank_admin", "auditor")


def _make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int):  # noqa: ANN202
    set_role_passwords(monkeypatch)
    seed_json = tmp_path / "bank_seed.json"
    seed_json.write_text(json.dumps({"version": "x", "generator_config_version": "x", "cheques": [], "accounts": [{
        "account_id": "a1", "split": "test", "account_number": ACC, "account_type": "savings", "ifsc": "XKLB0123456",
        "micr_code": "400701002", "bank_name": "Kaveri Lantern Bank", "branch": "MG Road", "holders": ["Ravi Kumar"],
        "signing_rule": "any_one", "cheque_book_start": "000100", "cheque_book_end": "000149", "balance_paise": 10_00_000 * 100,
        "status": "active", "signatories": [],
        "positive_pay": [{"cheque_number": CHQ, "amount_paise": 7_500_000, "payee": "Anita Traders", "date_iso": "2026-11-20"}],
    }]}), encoding="utf-8")
    seed(seed_json, tmp_path / "bank.db")
    bank = BankClient("http://bank")
    bank.client = TestClient(create_bank(str(tmp_path / "bank.db")))
    comps = FakeComponents(bank)
    orc = Orchestrator(get_engine(tmp_path / "app.db"), comps, store_dir=tmp_path / "store", clock=lambda: dt.date(2026, 11, 25))
    return create_app(orchestrator=orc, checker_amount_limit_paise=limit, serve_frontend=False), orc, comps


@pytest.fixture()
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    app, orc, comps = _make(tmp_path, monkeypatch, limit=1)  # limit 1 paise -> every proposal needs a checker
    with TestClient(app) as client:
        yield client, {r: login(client, r) for r in ROLES}, orc, comps


def _upload(client: TestClient, h: dict, mode: str = "paying") -> str:
    r = client.post("/cheques", files={"file": ("c.png", _png(), "image/png")}, data={"mode": mode}, headers=h)
    assert r.status_code == 202, r.text
    cid = r.json()["id"]
    client.headers.update(h)
    _wait(client, cid)
    client.headers.pop("Authorization", None)
    return cid


def test_unauthenticated_and_bad_login(api) -> None:  # noqa: ANN001
    client, H, *_ = api
    assert client.post("/auth/login", json={"username": "reviewer", "password": "wrong"}).status_code == 401
    assert client.post("/auth/login", json={"username": "nobody", "password": "x"}).status_code == 401
    for method, path in [("get", "/cheques/x"), ("get", "/review-queue"), ("get", "/checker-queue"), ("get", "/health"),
                         ("get", "/cheques/x/report.pdf"), ("get", "/cheques/x/audit"), ("post", "/cheques/x/replay"), ("get", "/audit")]:
        assert getattr(client, method)(path).status_code == 401, path
    assert client.get("/cheques/x", headers={"Authorization": "Bearer forged.token.value"}).status_code == 401
    assert client.get("/healthz").status_code == 200


def test_role_matrix(api) -> None:  # noqa: ANN001
    client, H, *_ = api
    cid = _upload(client, H["uploader"])
    allowed = {
        ("post", "/cheques"): {"uploader", "bank_admin"},
        ("get", "/review-queue"): {"reviewer", "bank_admin"},
        ("get", "/checker-queue"): {"checker", "bank_admin"},
        ("get", f"/cheques/{cid}/audit"): {"auditor", "bank_admin"},
        ("post", f"/cheques/{cid}/replay"): {"bank_admin"},
        ("get", "/audit"): {"auditor", "bank_admin"},
        ("get", f"/cheques/{cid}"): set(ROLES),
        ("get", f"/cheques/{cid}/report.pdf"): set(ROLES),
        ("post", f"/cheques/{cid}/review"): {"reviewer", "bank_admin"},
        ("post", f"/cheques/{cid}/check"): {"checker", "bank_admin"},
    }
    for (method, path), roles in allowed.items():
        for role in ROLES:
            kw: dict = {"headers": H[role]}
            if path == "/cheques":
                kw.update(files={"file": ("c.png", b"\x89PNGbad", "image/png")}, data={"mode": "paying"})
            elif path.endswith("/review"):
                kw["json"] = {"corrections": [], "proposed_outcome": "NOPE", "reason": "test"}
            elif path.endswith("/check"):
                kw["json"] = {"action": "approve", "reason": "test"}
            code = getattr(client, method)(path, **kw).status_code
            if role in roles:
                assert code != 403, (role, path, code)
            else:
                assert code == 403, (role, path, code)


def test_full_review_and_checker_flow_with_pdf(api) -> None:  # noqa: ANN001
    client, H, orc, comps = api
    comps.extractor.fields = good_fields()
    comps.extractor.fields["payee"] = rr("payee", "ANITA TRADRS", "uncertain", 0.5)  # misread, uncertain
    cid = _upload(client, H["uploader"], "presenting")
    res = client.get(f"/cheques/{cid}", headers=H["uploader"]).json()
    assert res["decision"]["outcome"] == "NEEDS_REVIEW"
    queue = client.get("/review-queue", headers=H["reviewer"]).json()
    assert [q["id"] for q in queue] == [cid]

    # every correction needs a reason; bad values rejected with a clear 409
    bad = client.post(f"/cheques/{cid}/review", headers=H["reviewer"], json={
        "corrections": [{"field": "payee", "value": "Anita Traders", "reason": ""}], "proposed_outcome": "APPROVED", "reason": "ok"})
    assert bad.status_code == 422
    bad2 = client.post(f"/cheques/{cid}/review", headers=H["reviewer"], json={
        "corrections": [{"field": "amount_figures", "value": "75000.50", "reason": "typo"}], "proposed_outcome": "APPROVED", "reason": "fine"})
    assert bad2.status_code == 409 and "paise" in bad2.json()["detail"]

    sub = client.post(f"/cheques/{cid}/review", headers=H["reviewer"], json={
        "corrections": [{"field": "payee", "value": "Anita Traders", "reason": "read from image: OCR dropped a letter"}],
        "proposed_outcome": "APPROVED", "reason": "payee corrected; all other checks pass"}).json()
    assert sub["checker_required"] is True and sub["stage"] == "REVIEWED" and sub["final_outcome"] is None
    assert sub["system_decision_after_corrections"] == "APPROVED"
    run = sub["run"]
    # originals untouched, corrected run recorded
    orig = client.get(f"/cheques/{cid}", headers=H["auditor"]).json()
    assert orig["fields"]["payee"]["value"] == "ANITA TRADRS" and orig["fields"]["payee"]["state"] == "uncertain"
    corrected = client.get(f"/cheques/{cid}", params={"run": run}, headers=H["auditor"]).json()
    assert corrected["fields"]["payee"]["value"] == "ANITA TRADERS" and corrected["fields"]["payee"]["calibration"] == "human_review"
    assert corrected["fields"]["payee"]["confidence"] is None  # no fake model score on a human value
    assert any(p.get("step") == "human_correction" for p in corrected["fields"]["payee"]["provenance"])
    assert corrected["decision"]["outcome"] == "APPROVED" and orig["decision"]["outcome"] == "NEEDS_REVIEW"
    assert client.get("/review-queue", headers=H["reviewer"]).json() == []

    # checker queue; the reviewer can't also be the checker (bank_admin can do both roles -> tested below)
    cq = client.get("/checker-queue", headers=H["checker"]).json()
    assert [c["id"] for c in cq] == [cid] and cq[0]["proposed_outcome"] == "APPROVED" and cq[0]["proposed_by"] == "reviewer"
    ok = client.post(f"/cheques/{cid}/check", headers=H["checker"], json={"action": "approve", "reason": "evidence checked"}).json()
    assert ok == {"stage": "CHECKED", "final_outcome": "APPROVED"}
    assert client.post(f"/cheques/{cid}/check", headers=H["checker"], json={"action": "approve", "reason": "again"}).status_code == 409

    hist = client.get(f"/cheques/{cid}/review-history", headers=H["auditor"]).json()
    assert [h["action"] for h in hist] == ["propose", "check_approve"]
    au = client.get(f"/cheques/{cid}/audit", headers=H["auditor"]).json()
    assert au["chain"]["ok"] and {"review.propose", "review.check_approve", "cheque.final_outcome"} <= {e["action"] for e in au["events"]}

    pdf = client.get(f"/cheques/{cid}/report.pdf", headers=H["uploader"])
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content[:4] == b"%PDF"
    text = _pdf_text(pdf.content)
    assert ACC not in text and "XXXXXXXX" + ACC[-4:] in text  # account masked except last 4
    assert "magnetic MICR ink" in text and "NOT a legal or forensic fraud determination" in text
    assert "APPROVED" in text and "reviewer" in text and "checker" in text and orig["image"]["sha256"] in text


def _pdf_text(data: bytes) -> str:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return " ".join(" ".join(p.get_text().split()) for p in doc)


def test_same_user_cannot_review_and_check(api) -> None:  # noqa: ANN001
    client, H, orc, comps = api
    cid = _upload(client, H["uploader"])  # paying -> NEEDS_REVIEW (signature not checked)
    r = client.post(f"/cheques/{cid}/review", headers=H["bank_admin"], json={
        "corrections": [], "proposed_outcome": "REJECTED", "reason": "cannot verify the signature"}).json()
    assert r["checker_required"] is True
    same = client.post(f"/cheques/{cid}/check", headers=H["bank_admin"], json={"action": "approve", "reason": "self-check"})
    assert same.status_code == 409 and "different user" in same.json()["detail"]
    # checker rejects the proposal -> back to the review queue
    back = client.post(f"/cheques/{cid}/check", headers=H["checker"], json={"action": "reject", "reason": "needs a second look"}).json()
    assert back == {"stage": "IN_REVIEW", "final_outcome": None}
    assert [q["id"] for q in client.get("/review-queue", headers=H["reviewer"]).json()] == [cid]


def test_cannot_approve_past_hard_rule_or_post_date(api) -> None:  # noqa: ANN001
    client, H, orc, comps = api
    comps.extractor.fields = good_fields()
    comps.extractor.fields["date"] = rr("date", "2026-11-20", "uncertain", 0.5)
    cid = _upload(client, H["uploader"], "presenting")
    # reviewer confirms a STALE date -> RL-01 now fails verified -> system REJECTED -> APPROVED not allowed
    r = client.post(f"/cheques/{cid}/review", headers=H["reviewer"], json={
        "corrections": [{"field": "date", "value": "2026-07-01", "reason": "read from image"}],
        "proposed_outcome": "APPROVED", "reason": "looks fine"})
    assert r.status_code == 409 and "REJECTED" in r.json()["detail"] and "RL-01" in r.json()["detail"]
    ok = client.post(f"/cheques/{cid}/review", headers=H["reviewer"], json={
        "corrections": [{"field": "date", "value": "2026-07-01", "reason": "read from image"}],
        "proposed_outcome": "REJECTED", "reason": "stale cheque"}).json()
    assert ok["system_decision_after_corrections"] == "REJECTED" and ok["checker_required"] is True
    # post-dated (verified) -> only ON_HOLD may be proposed
    cid2 = _upload(client, H["uploader"], "presenting")
    bad = client.post(f"/cheques/{cid2}/review", headers=H["reviewer"], json={
        "corrections": [{"field": "date", "value": "2027-01-15", "reason": "read from image"}],
        "proposed_outcome": "APPROVED", "reason": "fine"})
    assert bad.status_code == 409 and "ON_HOLD" in bad.json()["detail"]
    au = client.get(f"/cheques/{cid}/audit", headers=H["auditor"]).json()
    assert "review.proposal_blocked" in {e["action"] for e in au["events"]} and au["chain"]["ok"]


def test_checker_not_required_below_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, orc, comps = _make(tmp_path, monkeypatch, limit=10_00_000 * 100)  # Rs 10 lakh
    with TestClient(app) as client:
        H = {r: login(client, r) for r in ROLES}
        cid = _upload(client, H["uploader"])
        res = client.post(f"/cheques/{cid}/review", headers=H["reviewer"], json={
            "corrections": [], "proposed_outcome": "APPROVED", "reason": "signature compared manually with specimen"}).json()
        assert res["checker_required"] is False and res["final_outcome"] == "APPROVED"
        assert client.get("/checker-queue", headers=H["checker"]).json() == []
        # paying + final APPROVED -> presentation recorded at the bank
        assert comps.bank.cheque_status(ACC, CHQ).data["presented_before"] is True
        # re-presenting the SAME leaf is now a verified duplicate (AC-06, hard) -> REJECTED, never in review
        dup = _upload(client, H["uploader"])
        assert client.get(f"/cheques/{dup}", headers=H["auditor"]).json()["decision"]["deciding_rule"] == "AC-06"
        # a proposed REJECTED always needs a checker, whatever the amount (use another issued leaf)
        f = good_fields()
        f["micr_line"].value_normalised = {**f["micr_line"].value_normalised, "cheque_number": "000106"}  # type: ignore[dict-item]
        comps.extractor.fields = f
        cid2 = _upload(client, H["uploader"])
        r2 = client.post(f"/cheques/{cid2}/review", headers=H["reviewer"], json={
            "corrections": [], "proposed_outcome": "REJECTED", "reason": "signature differs from specimen"}).json()
        assert r2["checker_required"] is True and r2["final_outcome"] is None
        # a system-APPROVED cheque is not in the review queue and cannot be reviewed
        cid3 = _upload(client, H["uploader"], "presenting")
        assert client.post(f"/cheques/{cid3}/review", headers=H["reviewer"], json={
            "corrections": [], "proposed_outcome": "REJECTED", "reason": "trying anyway"}).status_code == 409
