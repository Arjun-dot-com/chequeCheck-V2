"""Phase 8: individual identity, attribution that cannot be spoofed, append-only history, lifecycle, users tab API."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from tests.test_api_e2e import FakeComponents, _png, _wait, login, rr, set_role_passwords

PEOPLE = {
    "asha.rao": ("Asha Rao", "uploader", "asha@example.test"),
    "bala.iyer": ("Bala Iyer", "reviewer", None),
    "chitra.nair": ("Chitra Nair", "checker", "chitra@example.test"),
    "dev.menon": ("Dev Menon", "auditor", None),
    "esha.pillai": ("Esha Pillai", "bank_admin", None),
}
PW = "correct-horse-battery"


class UnknownIdentifier:
    def identify(self, img):  # noqa: ANN001, ANN201, ARG002
        from cv_core.formats.identify import FormatResult

        return FormatResult(format="unknown", status="unknown", layout="idrbt/axis", similarity=0.4, margin=0.01,
                            index_version="test", reasons=["below threshold"])


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    from api.main import create_app
    from core.db import get_engine
    from core.orchestrator import Orchestrator

    set_role_passwords(monkeypatch)
    comps = FakeComponents(None)
    comps.extractor.fields["payee"] = rr("payee", "ANITA TRADRS", "uncertain", 0.4)  # forces NEEDS_REVIEW
    orc = Orchestrator(get_engine(tmp_path / "app.db"), comps, store_dir=tmp_path / "store", clock=lambda: dt.date(2026, 11, 25))
    app = create_app(orchestrator=orc, serve_frontend=False)
    with TestClient(app) as admin:
        admin.headers.update(login(admin, "bank_admin"))  # shared bootstrap account creates the individuals
        ids = {}
        for u, (name, role, email) in PEOPLE.items():
            r = admin.post("/users", json={"username": u, "full_name": name, "email": email, "role": role, "password": PW})
            assert r.status_code == 201, r.text
            ids[u] = r.json()["user_id"]

        def as_(username: str) -> dict[str, str]:
            r = admin.post("/auth/login", json={"username": username, "password": PW})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['token']}"}

        yield admin, orc, comps, ids, as_


def _upload(admin: TestClient, hdr: dict, **extra: str) -> str:
    r = admin.post("/cheques", headers=hdr, files={"file": ("c.png", _png(), "image/png")}, data={"mode": "presenting", **extra})
    assert r.status_code == 202, r.text
    return r.json()["id"]


def _get(admin: TestClient, hdr: dict, path: str) -> dict | list:
    r = admin.get(path, headers=hdr)
    assert r.status_code == 200, (path, r.status_code, r.text)
    return r.json()


# ------------------------------------------------------------------ full flow with real people
def test_each_action_is_attributed_to_the_authenticated_individual(world) -> None:  # noqa: ANN001
    admin, orc, _, ids, as_ = world
    asha, bala, chitra, dev = as_("asha.rao"), as_("bala.iyer"), as_("chitra.nair"), as_("dev.menon")

    # spoof attempt: extra form fields naming someone else are ignored - identity comes from the token
    cid = _upload(admin, asha, uploaded_by="bala.iyer", actor="Bala Iyer", user_id=ids["bala.iyer"])
    res = _wait(admin, cid)
    assert res["decision"]["outcome"] == "NEEDS_REVIEW"
    assert res["uploaded_by"]["user_id"] == ids["asha.rao"] and res["uploaded_by"]["full_name"] == "Asha Rao"

    assert admin.post(f"/cheques/{cid}/review/start", headers=bala).status_code == 200
    assert admin.post(f"/cheques/{cid}/remarks", headers=bala, json={"text": "payee spelling differs from image"}).status_code == 201
    # spoof attempt inside a JSON body: rejected outright
    spoof = admin.post(f"/cheques/{cid}/review", headers=bala, json={
        "corrections": [], "proposed_outcome": "REJECTED", "reason": "x" * 5, "username": "chitra.nair"})
    assert spoof.status_code == 422
    spoof2 = admin.post(f"/cheques/{cid}/remarks", headers=bala, json={"text": "hello there", "user_id": ids["dev.menon"]})
    assert spoof2.status_code == 422
    r = admin.post(f"/cheques/{cid}/review", headers=bala, json={
        "corrections": [{"field": "payee", "value": "Anita Traders", "reason": "read from image"}],
        "proposed_outcome": "REJECTED", "reason": "signature missing on leaf"})
    assert r.status_code == 200, r.text
    assert r.json()["checker_required"] is True
    assert admin.post(f"/cheques/{cid}/check", headers=chitra, json={"action": "approve", "reason": "confirmed reject"}).status_code == 200

    lc = _get(admin, dev, f"/cheques/{cid}/activity")
    stages = [(x["stage"], x["actor"]["name"], x["actor"]["role"]) for x in lc["stages"]]
    assert stages[0] == ("Uploaded", "Asha Rao", "uploader")
    by_stage = {s: (n, r) for s, n, r in stages}
    assert by_stage["Processing"][1] is None and by_stage["System decision"][1] is None  # system, not a person
    assert by_stage["Review started"] == ("Bala Iyer", "reviewer")
    assert by_stage["Remark added"] == ("Bala Iyer", "reviewer")
    assert by_stage["Field corrected"] == ("Bala Iyer", "reviewer")
    assert by_stage["Reviewed"] == ("Bala Iyer", "reviewer")
    assert by_stage["Checked"] == ("Chitra Nair", "checker")
    assert by_stage["Final decision"] == ("Chitra Nair", "checker")
    corr = next(x for x in lc["stages"] if x["stage"] == "Field corrected")
    assert corr["before"]["value"] == "ANITA TRADRS" and corr["after"]["value"] == "ANITA TRADERS" and corr["field"] == "payee"
    # the uploader identity was never overwritten by later handlers
    assert lc["uploaded_by"]["user_id"] == ids["asha.rao"]
    assert _get(admin, dev, f"/cheques/{cid}")["uploaded_by"]["full_name"] == "Asha Rao"
    # no stage that did not happen
    assert "Format changed" not in by_stage and "Returned by checker" not in by_stage

    # Users tab (auditor, read-only): real people with their actions on this cheque
    users = {u["username"]: u for u in _get(admin, dev, "/users")}
    assert users["bala.iyer"]["full_name"] == "Bala Iyer" and users["chitra.nair"]["email"] == "chitra@example.test"
    assert users["bala.iyer"]["event_count"] >= 4 and users["reviewer"]["kind"] == "shared_role"
    act = _get(admin, dev, f"/users/{ids['bala.iyer']}/activity")["events"]
    mine = [(e["action"], e["cheque_id"], e["actor"]["name"], e["actor"]["role"]) for e in act if e["cheque_id"] == cid]
    assert ("review.propose", cid, "Bala Iyer", "reviewer") in mine and ("field.corrected", cid, "Bala Iyer", "reviewer") in mine
    assert all(e["actor"]["user_id"] == ids["bala.iyer"] for e in act)


def test_snapshots_keep_history_understandable_after_profile_changes(world) -> None:  # noqa: ANN001
    admin, _, _, ids, as_ = world
    cid = _upload(admin, as_("asha.rao"))
    _wait(admin, cid)
    r = admin.post(f"/users/{ids['asha.rao']}/profile", json={"full_name": "Asha Rao-Kumar", "reason": "name change"})
    assert r.status_code == 200
    r = admin.post(f"/users/{ids['asha.rao']}/role", json={"role": "reviewer", "reason": "moved team"})
    assert r.status_code == 200
    ev = _get(admin, admin.headers, f"/users/{ids['asha.rao']}/activity")["events"]
    up = next(e for e in ev if e["action"] == "cheque.received")
    assert up["actor"]["name"] == "Asha Rao" and up["actor"]["role"] == "uploader"  # as it was at the time
    rc = next(e for e in _get(admin, admin.headers, "/activity?action=user.role_changed"))
    assert rc["before"]["role"] == "uploader" and rc["after"]["role"] == "reviewer"
    assert rc["actor"]["username"] == "bank_admin" and rc["actor"]["attribution"] == "shared_role"


# ------------------------------------------------------------------ spoofing / escalation
def test_forged_or_altered_tokens_are_rejected(world) -> None:  # noqa: ANN001
    admin, _, _, ids, as_ = world
    asha = as_("asha.rao")
    tok = asha["Authorization"].split()[1]
    claims = jwt.decode(tok, options={"verify_signature": False})
    forged = jwt.encode({**claims, "sub": ids["esha.pillai"], "role": "bank_admin"}, "not-the-secret-" * 4, algorithm="HS256")
    assert admin.get("/users", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    h, p, sig = tok.split(".")
    import base64
    import json as _j

    body = _j.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    body["role"] = "bank_admin"
    p2 = base64.urlsafe_b64encode(_j.dumps(body).encode()).decode().rstrip("=")
    assert admin.get("/users", headers={"Authorization": f"Bearer {h}.{p2}.{sig}"}).status_code == 401
    # even a correctly signed token whose ROLE claim is wrong cannot escalate: the role is read from the database
    from core.auth import AuthService

    secret = admin.app.state.auth.secret  # type: ignore[attr-defined]
    elevated = jwt.encode({**claims, "role": "bank_admin"}, secret, algorithm="HS256")
    assert admin.get("/users", headers={"Authorization": f"Bearer {elevated}"}).status_code == 403
    assert isinstance(admin.app.state.auth, AuthService)  # type: ignore[attr-defined]


def test_role_and_status_changes_apply_immediately_to_existing_tokens(world) -> None:  # noqa: ANN001
    admin, _, _, ids, as_ = world
    bala = as_("bala.iyer")
    assert admin.get("/review-queue", headers=bala).status_code == 200
    admin.post(f"/users/{ids['bala.iyer']}/role", json={"role": "auditor", "reason": "rotation"})
    assert admin.get("/review-queue", headers=bala).status_code == 403  # same token, new role
    admin.post(f"/users/{ids['bala.iyer']}/status", json={"status": "disabled", "reason": "left the bank"})
    assert admin.get("/me", headers=bala).status_code == 401
    assert admin.post("/auth/login", json={"username": "bala.iyer", "password": PW}).status_code == 401


def test_permissions_on_user_management(world) -> None:  # noqa: ANN001
    admin, _, _, ids, as_ = world
    asha, dev, esha = as_("asha.rao"), as_("dev.menon"), as_("esha.pillai")
    new = {"username": "farah.k", "full_name": "Farah K", "role": "uploader", "password": PW}
    assert admin.get("/users", headers=asha).status_code == 403  # uploader cannot see the Users tab
    assert admin.get("/users", headers=dev).status_code == 200  # auditor: read-only
    assert admin.post("/users", headers=dev, json=new).status_code == 403
    assert admin.post(f"/users/{ids['asha.rao']}/role", headers=dev, json={"role": "bank_admin", "reason": "please"}).status_code == 403
    assert admin.post(f"/users/{ids['esha.pillai']}/role", headers=esha, json={"role": "auditor", "reason": "self"}).status_code == 400
    assert admin.post("/users", headers=esha, json={**new, "username": "checker"}).status_code == 400  # reserved name
    assert admin.post("/users", headers=esha, json={**new, "created_by_id": ids["dev.menon"]}).status_code == 422
    r = admin.post("/users", headers=esha, json=new)
    assert r.status_code == 201 and r.json()["created_by_id"] == ids["esha.pillai"]
    assert "password_hash" not in r.json() and all("password_hash" not in u for u in _get(admin, dev, "/users"))
    assert admin.get(f"/users/{ids['bala.iyer']}/activity", headers=asha).status_code == 403
    assert admin.get("/me/activity", headers=asha).status_code == 200  # own history is always visible


def test_maker_cannot_be_their_own_checker(world) -> None:  # noqa: ANN001
    admin, _, _, _, as_ = world
    esha = as_("esha.pillai")  # bank_admin holds both review and check permissions
    cid = _upload(admin, esha)
    _wait(admin, cid)
    r = admin.post(f"/cheques/{cid}/review", headers=esha, json={"corrections": [], "proposed_outcome": "REJECTED", "reason": "bad leaf"})
    assert r.status_code == 200
    assert admin.post(f"/cheques/{cid}/check", headers=esha, json={"action": "approve", "reason": "self check"}).status_code == 409


# ------------------------------------------------------------------ append-only + honest history
def test_audit_history_cannot_be_edited_and_legacy_rows_are_not_backfilled(world) -> None:  # noqa: ANN001
    admin, orc, _, ids, as_ = world
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from core.db import GENESIS, AuditLog, _row_hash, verify_chain
    from core.users import actor_view

    cid = _upload(admin, as_("asha.rao"))
    _wait(admin, cid)
    with Session(orc.engine) as s:
        with pytest.raises(IntegrityError):
            s.exec(text("UPDATE auditlog SET actor_name = 'Someone Else' WHERE actor_id = :a").bindparams(a=ids["asha.rao"]))  # type: ignore[call-overload]
            s.commit()
    with Session(orc.engine) as s:
        assert verify_chain(s)[0]
        last = s.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()  # type: ignore[union-attr]
        legacy = AuditLog(at="2026-11-01T00:00:00.000+00:00", actor="reviewer", action="review.propose", entity=f"cheque:{cid}",
                          payload="{}", prev_hash=last.hash, hash="")
        legacy.hash = _row_hash(legacy.prev_hash, legacy.at, legacy.actor, legacy.action, legacy.entity, legacy.payload)
        s.add(legacy)
        s.commit()
        assert verify_chain(s)[0]  # v1 rows still verify next to v2 rows
        v = actor_view(legacy)
        assert v["attribution"] == "not_recorded" and v["name"] is None and v["role"] is None and "before individual attribution" in v["note"]
    assert GENESIS == "0" * 64
    # there is no API that edits or deletes history
    paths = {(r.path, m) for r in admin.app.routes for m in getattr(r, "methods", set())}  # type: ignore[attr-defined]
    assert not any(m in ("DELETE", "PUT", "PATCH") for _, m in paths)
    assert not any("/audit" in pth and m == "POST" for pth, m in paths)


# ------------------------------------------------------------------ manual format override
def test_manual_format_override_is_recorded_and_reprocesses(world) -> None:  # noqa: ANN001
    admin, orc, comps, ids, as_ = world
    comps.format_identifier = UnknownIdentifier()
    asha, bala, dev = as_("asha.rao"), as_("bala.iyer"), as_("dev.menon")
    cid = _upload(admin, asha)
    res = _wait(admin, cid)
    assert res["format"]["status"] == "unknown" and res["decision"]["deciding_rule"] in ("FM-01", "field:payee")
    assert admin.post(f"/cheques/{cid}/format", headers=dev, json={"format": "idrbt", "reason": "looks like axis"}).status_code == 403
    assert admin.post(f"/cheques/{cid}/format", headers=bala, json={"format": "nope", "reason": "x" * 5}).status_code == 409
    r = admin.post(f"/cheques/{cid}/format", headers=bala, json={"format": "idrbt", "reason": "Axis Bank leaf, header faded"})
    assert r.status_code == 200, r.text
    run = r.json()["run"]
    after = _get(admin, dev, f"/cheques/{cid}")
    assert after["format"]["selection"] == "manual" and after["format"]["format"] == "idrbt"
    assert after["format"]["automatic_prediction"]["status"] == "unknown"  # automatic evidence kept
    assert after["review"]["base_run"] == run and run in after["runs"]
    fm = next(c for c in _get(admin, dev, f"/cheques/{cid}?run={run}")["checks"] if c["rule_id"] == "FM-01")
    assert fm["outcome"] == "pass"
    ev = next(e for e in _get(admin, dev, f"/activity?cheque_id={cid}&action=cheque.format_override"))
    assert ev["actor"]["name"] == "Bala Iyer" and ev["before"]["status"] == "unknown" and ev["after"]["format"] == "idrbt"
    q = [x for x in _get(admin, bala, "/review-queue") if x["id"] == cid]
    assert q and q[0]["base_run"] == run  # reviewers now work from the re-processed run
    r = admin.post(f"/cheques/{cid}/review", headers=bala, json={"corrections": [{"field": "payee", "value": "Anita Traders", "reason": "image"}],
                                                                  "proposed_outcome": "APPROVED", "reason": "all good"})
    assert r.status_code == 200 and r.json()["run"] == run + 1


def test_format_override_cannot_release_a_cheque_from_review(world) -> None:  # noqa: ANN001
    """Everything confident, only the format unknown -> NEEDS_REVIEW (FM-01). After a person sets the format the
    re-processed run is APPROVED by the system, but a human review is still owed: the override alone releases nothing."""
    admin, _, comps, _, as_ = world
    comps.format_identifier = UnknownIdentifier()
    comps.extractor.fields["payee"] = rr("payee", "ANITA TRADERS")
    asha, bala = as_("asha.rao"), as_("bala.iyer")
    cid = _upload(admin, asha)
    res = _wait(admin, cid)
    assert res["decision"]["outcome"] == "NEEDS_REVIEW" and res["decision"]["deciding_rule"] == "FM-01"
    r = admin.post(f"/cheques/{cid}/format", headers=asha, json={"format": "cts2010_synthetic", "reason": "our own leaf"})
    assert r.status_code == 200 and r.json()["decision"] == "APPROVED"
    after = _get(admin, bala, f"/cheques/{cid}")
    assert after["review"]["awaiting_review"] is True and after["review"]["final_outcome"] is None
    assert any(x["id"] == cid for x in _get(admin, bala, "/review-queue"))
    r = admin.post(f"/cheques/{cid}/review", headers=bala, json={"corrections": [], "proposed_outcome": "APPROVED", "reason": "format confirmed"})
    assert r.status_code == 200 and r.json()["final_outcome"] == "APPROVED"  # finalised by a person (below checker limit)


def test_report_export_and_login_are_attributed(world) -> None:  # noqa: ANN001
    admin, _, _, ids, as_ = world
    asha, dev = as_("asha.rao"), as_("dev.menon")
    cid = _upload(admin, asha)
    _wait(admin, cid)
    assert admin.get(f"/cheques/{cid}/report.pdf", headers=dev).status_code == 200
    ev = _get(admin, dev, f"/users/{ids['dev.menon']}/activity")["events"]
    assert {"report.exported", "user.login"} <= {e["action"] for e in ev}
    exp = next(e for e in ev if e["action"] == "report.exported")
    assert exp["cheque_id"] == cid and exp["actor"]["name"] == "Dev Menon" and exp["actor"]["role"] == "auditor"
    me = _get(admin, asha, "/me")
    assert me["full_name"] == "Asha Rao" and me["user_id"] == ids["asha.rao"] and "upload" in me["permissions"]
