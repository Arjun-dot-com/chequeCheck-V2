"""Mock bank API + bank client + account/date rules against it (in-process HTTP via ASGI transport)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.bank_client import BankClient
from mock_bank.app import create_app
from mock_bank.seed import seed
from validation.engine import RulesEngine
from validation.rules_base import FieldView, QualityMetrics
from validation.rules_catalogue import add_months

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bank(tmp_path: Path):  # noqa: ANN201
    seed_json = tmp_path / "bank_seed.json"
    seed_json.write_text(json.dumps({"version": "x", "generator_config_version": "x", "cheques": [], "accounts": [{
        "account_id": "a1", "split": "test", "account_number": "123456789012", "account_type": "savings",
        "ifsc": "XKLB0123456", "micr_code": "400701002", "bank_name": "Kaveri Lantern Bank", "branch": "MG Road, Pune",
        "holders": ["Ravi Kumar"], "signing_rule": "any_one", "cheque_book_start": "000100", "cheque_book_end": "000149",
        "balance_paise": 10_00_000 * 100, "status": "active",
        "signatories": [{"signatory_id": "s1", "name": "Ravi Kumar", "signature_font": "Caveat", "ref_signatures": ["ref_signatures/s1_0.png"]}],
        "positive_pay": [{"cheque_number": "000105", "amount_paise": 75_000 * 100, "payee": "Anita Traders", "date_iso": "2026-11-20"}],
    }]}), encoding="utf-8")
    db = tmp_path / "bank.db"
    seed(seed_json, db)
    app = create_app(str(db))
    client = BankClient("http://bank")
    tc = TestClient(app)
    client.client = tc  # TestClient is an httpx.Client subclass bound to the ASGI app
    return client, tc


def test_mock_bank_endpoints(bank) -> None:  # noqa: ANN001
    client, tc = bank
    assert tc.get("/accounts/123456789012").json()["status"] == "active"
    assert tc.get("/accounts/000").status_code == 404
    st = tc.get("/accounts/123456789012/cheques/000105/status").json()
    assert st == {"issued": True, "stopped": False, "presented_before": False, "presented_at": None}
    assert tc.get("/accounts/123456789012/cheques/000999/status").json()["issued"] is False
    assert tc.get("/positive-pay/123456789012/000105").json()["amount_paise"] == 7_500_000
    assert tc.get("/positive-pay/123456789012/000106").status_code == 404
    assert len(tc.get("/accounts/123456789012/signatures").json()) == 1
    assert len(tc.get("/accounts/123456789012/history").json()["items"]) >= 4
    r1 = tc.post("/presentations", json={"account": "123456789012", "cheque_no": "000105", "ref": "c1"}).json()
    r2 = tc.post("/presentations", json={"account": "123456789012", "cheque_no": "000105", "ref": "c1"}).json()
    assert r2["idempotent"] is True and r1["id"] == r2["id"]
    assert tc.get("/accounts/123456789012/cheques/000105/status").json()["presented_before"] is True
    assert tc.get("/accounts/123456789012/cheques/000105/status", params={"exclude_ref": "c1"}).json()["presented_before"] is False
    # demo accounts
    assert tc.get("/accounts/902718365412").json()["status"] == "frozen"
    assert tc.get("/accounts/902718365423/cheques/000123/status").json()["stopped"] is True


def _fields(acc: str = "123456789012", chq: str = "000105", amount: int = 7_500_000, date: str = "2026-11-20",
            payee: str = "ANITA TRADERS", state: str = "confident") -> dict[str, FieldView]:
    def fv(v: object, st: str = state) -> FieldView:
        return FieldView(state=st, value=v, raw_text=str(v), source="detector")  # type: ignore[arg-type]

    return {"payee": fv(payee), "amount_words": fv(amount), "amount_figures": fv(amount), "date": fv(date),
            "account_number": fv(acc), "ifsc": fv("XKLB0123456"),
            "micr_line": fv({"cheque_number": chq, "micr_code": "400701002", "bank_code": "701", "layout": "synthetic_v1"}),
            "signature": FieldView(state="unsupported", source="detector")}


Q = QualityMetrics(width_px=1600, height_px=729, laplacian_var=300.0, glare_frac=0.0, skew_deg=0.5)


def _run(client, flds, mode="paying", today=dt.date(2026, 11, 25)):  # noqa: ANN001, ANN202
    eng = RulesEngine()
    # Phase 7: EX-06 is CTS-2010-scoped, so these synthetic-bank cheques carry their (CTS-2010) format
    ctx = eng.context(mode, flds, today, Q, client, cheque_ref="ref-x",
                      cheque_format={"status": "identified", "format": "cts2010_synthetic", "layout": "cts2010_synthetic/x"})
    return {c.rule_id: c for c in eng.run(ctx)}


def test_paying_mode_account_rules(bank) -> None:  # noqa: ANN001
    client, _ = bank
    c = _run(client, _fields())
    assert c["AC-01"].outcome == "pass" and c["AC-02"].outcome == "pass" and c["AC-03"].outcome == "pass"
    assert c["AC-04"].outcome == "pass" and c["AC-05"].outcome == "pass" and c["AC-06"].outcome == "pass"
    assert c["AC-05"].requirement == "required"  # Rs 75,000 >= Rs 50,000
    assert c["SG-01"].outcome == "not_checked" and "component_unavailable" in c["SG-01"].reason
    assert c["RL-03"].outcome == "not_checked" and c["EX-06"].outcome == "pass" and c["EX-01"].outcome == "pass"
    # Positive Pay mismatch on amount
    c2 = _run(client, _fields(amount=8_000_000))
    assert c2["AC-05"].outcome == "fail_verified" and "amount" in c2["AC-05"].details["mismatch"]
    # unissued leaf / unknown account / insufficient funds
    assert _run(client, _fields(chq="000999"))["AC-02"].outcome == "fail_verified"
    unknown = _run(client, _fields(acc="111111111111"))
    assert unknown["AC-01"].outcome == "fail_unverified"  # a lookup miss may be a misread -> never verified
    assert unknown["AC-03"].outcome == "not_checked" and unknown["AC-06"].outcome == "not_checked"  # never 'pass'
    assert unknown["AC-02"].outcome == "not_checked"  # unknown account: never a verified 'leaf not issued'
    # amount-based failures need BOTH amount reads confident to be verified
    f2 = _fields(amount=20_00_000 * 100)
    f2["amount_figures"] = FieldView(state="uncertain", value=None, raw_text="??")
    assert _run(client, f2)["AC-04"].outcome == "fail_unverified"
    assert _run(client, _fields(amount=20_00_000 * 100))["AC-04"].outcome == "fail_verified"
    # same failure with an uncertain account number -> unverified
    f = _fields(acc="111111111111")
    f["account_number"] = FieldView(state="uncertain", value="111111111111", raw_text="x")
    assert _run(client, f)["AC-01"].outcome == "fail_unverified"


def test_presenting_mode_account_rules_not_applicable(bank) -> None:  # noqa: ANN001
    c = _run(bank[0], _fields(), mode="presenting")
    for r in ("AC-01", "AC-02", "AC-03", "AC-04", "AC-05", "AC-06", "SG-01", "TM-02"):
        assert c[r].outcome == "not_applicable"


def test_bank_down_gives_not_checked() -> None:
    down = BankClient("http://127.0.0.1:9", timeout_s=0.3)
    c = _run(down, _fields())
    for r in ("AC-01", "AC-02", "AC-03", "AC-04", "AC-05", "AC-06", "TM-02"):
        assert c[r].outcome == "not_checked" and "component_unavailable" in c[r].reason, r
    assert _run(None, _fields())["AC-01"].outcome == "not_checked"


def test_date_rules() -> None:
    assert add_months(dt.date(2026, 8, 31), 3) == dt.date(2026, 11, 30)
    c = _run(None, _fields(date="2026-08-24"), mode="presenting", today=dt.date(2026, 11, 25))
    assert c["RL-01"].outcome == "fail_verified" and c["RL-01"].hard
    c = _run(None, _fields(date="2026-08-25"), mode="presenting", today=dt.date(2026, 11, 25))
    assert c["RL-01"].outcome == "pass"
    c = _run(None, _fields(date="2026-12-01"), mode="presenting", today=dt.date(2026, 11, 25))
    assert c["RL-02"].outcome == "fail_verified" and c["RL-02"].details["release_date"] == "2026-12-01"
    c = _run(None, _fields(date="2026-12-01", state="uncertain"), mode="presenting")
    assert c["RL-02"].outcome == "fail_unverified"


def test_image_quality_rule() -> None:
    eng = RulesEngine()
    bad = QualityMetrics(width_px=600, height_px=300, laplacian_var=3.0, glare_frac=0.2, skew_deg=12.0)
    c = {x.rule_id: x for x in eng.run(eng.context("presenting", _fields(), dt.date(2026, 11, 25), bad))}
    assert c["IQ-01"].outcome == "fail_verified" and "blur" in c["IQ-01"].reason and "glare" in c["IQ-01"].reason


def test_log_masking() -> None:
    from core.logmask import mask

    assert mask("GET /accounts/123456789012/balance") == "GET /accounts/XXXXXXXX9012/balance"
    assert mask("cheque 000105 amount 7500000") == "cheque 000105 amount 7500000"  # < 9 digits untouched
