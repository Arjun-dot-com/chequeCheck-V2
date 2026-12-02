"""Phase 9: evaluation maths, scenario safety checker, attribution persistence across an application restart."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eval.p9_eval import cer, payee_norm, wer
from eval.p9_system import check

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ metric maths
def test_error_rates_and_normalisation() -> None:
    assert cer("RAVI KUMAR", "Ravi  Kumar") == 0.0
    assert cer("RAVI KUMR", "Ravi Kumar") == pytest.approx(1 / 10)
    assert cer(None, "abc") == 1.0
    assert wer("one lakh fifty thousand", "One Lakh Fifty Thousand") == 0.0
    assert wer("one lack fifty thousand", "one lakh fifty thousand") == pytest.approx(0.25)
    assert payee_norm("Mr. A.  Kumar") == "MR A KUMAR"


def _res(outcome: str, states: dict | None = None, values: dict | None = None, checks: dict | None = None, fmt: str = "cts2010_synthetic") -> dict:
    st = {k: "confident" for k in ("payee", "amount_words", "amount_figures", "date", "micr_line")}
    st.update(states or {})
    vals = {"payee": "RAVI KUMAR", "amount_words": 100_00, "amount_figures": 100_00, "date": "2026-11-20",
            "micr_line": {"cheque_number": "123456"}}
    vals.update(values or {})
    return {"decision": {"outcome": outcome, "deciding_rule": "x", "step": 7}, "failed": False, "format": {"format": fmt, "status": "identified"},
            "fields": {k: {"state": st[k], "value": vals[k], "raw_text": str(vals[k])} for k in st},
            "checks": [{"rule_id": k, "outcome": v} for k, v in (checks or {}).items()]}


GT = {"amount_paise": 100_00, "date": "2026-11-20", "payee": "RAVI KUMAR", "cheque_number": "123456"}


def test_checker_flags_silent_approval_and_accepts_honest_outcomes() -> None:
    sc = {"name": "cts2010_clean_2", "gt": GT, "expect": None}
    assert check(sc, _res("APPROVED"))["passed"]
    bad = check(sc, _res("APPROVED", values={"amount_figures": 900_00, "amount_words": 900_00}))
    assert not bad["passed"] and any("WRONG" in p for p in bad["problems"])
    assert not check(sc, _res("APPROVED", states={"date": "uncertain"}))["passed"]
    # a wrong value that the system marked uncertain and sent to review is honest behaviour
    assert check(sc, _res("NEEDS_REVIEW", states={"amount_figures": "uncertain"}, values={"amount_figures": 900_00}))["passed"]


def test_checker_scenario_specific_properties() -> None:
    blur = {"name": "blurry", "gt": GT, "expect": ["RECAPTURE"]}
    assert check(blur, _res("RECAPTURE"))["passed"] and not check(blur, _res("NEEDS_REVIEW"))["passed"]
    inv = {"name": "invalid_date", "gt": {"date_written": "31042046"}, "expect": ["NEEDS_REVIEW"]}
    fixed = check(inv, _res("NEEDS_REVIEW", values={"date": "2046-05-01"}, checks={"EX-03": "pass"}))
    assert not fixed["passed"] and any("impossible date" in p for p in fixed["problems"])
    assert check(inv, _res("NEEDS_REVIEW", values={"date": None}, states={"date": "uncertain"}, checks={"EX-03": "fail_unverified"}))["passed"]
    unk = {"name": "unsupported_layout", "gt": {}, "expect": ["NEEDS_REVIEW", "RECAPTURE"], "fmt": "unknown"}
    assert not check(unk, _res("NEEDS_REVIEW", fmt="idrbt"))["passed"]
    assert check(unk, _res("NEEDS_REVIEW", fmt="unknown"))["passed"]
    mm = {"name": "amount_mismatch", "gt": {**GT, "figures_paise": 500_00}, "expect": ["NEEDS_REVIEW", "RECAPTURE"]}
    assert not check(mm, _res("REJECTED"))["passed"]  # mismatches are never auto-rejected (policy: always a human)


# ------------------------------------------------------------------ attribution persists across a restart
def test_attribution_persists_across_application_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from api.main import create_app
    from core.db import get_engine
    from core.orchestrator import Orchestrator
    from tests.test_api_e2e import FakeComponents, _png, _wait, login, rr, set_role_passwords

    set_role_passwords(monkeypatch)
    comps = FakeComponents(None)
    comps.extractor.fields["payee"] = rr("payee", "ANITA TRADRS", "uncertain", 0.4)

    def app():  # noqa: ANN202
        return create_app(orchestrator=Orchestrator(get_engine(tmp_path / "app.db"), comps, store_dir=tmp_path / "s",
                                                    clock=lambda: dt.date(2026, 11, 25)), serve_frontend=False)
    with TestClient(app()) as c:
        adm = login(c, "bank_admin")
        c.headers.update(adm)  # _wait polls with the client's default headers
        for u, n, r in (("asha.rao", "Asha Rao", "uploader"), ("bala.iyer", "Bala Iyer", "reviewer")):
            assert c.post("/users", headers=adm, json={"username": u, "full_name": n, "role": r, "password": "pw-long-enough"}).status_code == 201
        tok = lambda u: {"Authorization": "Bearer " + c.post("/auth/login", json={"username": u, "password": "pw-long-enough"}).json()["token"]}  # noqa: E731
        a, b = tok("asha.rao"), tok("bala.iyer")
        cid = c.post("/cheques", headers=a, files={"file": ("c.png", _png(), "image/png")}, data={"mode": "presenting"}).json()["id"]
        _wait(c, cid)
        c.post(f"/cheques/{cid}/review", headers=b, json={"corrections": [{"field": "payee", "value": "Anita Traders", "reason": "image"}],
                                                          "proposed_outcome": "REJECTED", "reason": "test reject"})
        before = c.get(f"/cheques/{cid}/activity", headers=adm).json()
    with TestClient(app()) as c2:  # a new application instance on the same database
        adm2 = login(c2, "bank_admin")
        after = c2.get(f"/cheques/{cid}/activity", headers=adm2).json()
        assert json.dumps(after["stages"], sort_keys=True) == json.dumps(before["stages"], sort_keys=True)
        assert after["stages"][0]["actor"]["name"] == "Asha Rao"
        assert any(s["stage"] == "Field corrected" and s["actor"]["name"] == "Bala Iyer" and s["before"]["value"] == "ANITA TRADRS" for s in after["stages"])
        assert c2.get("/health", headers=adm2).json()["audit_chain"]["ok"]
