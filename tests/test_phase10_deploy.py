"""Phase 10: deployment wiring (Vercel proxy coverage, no localhost/secrets in the frontend), retry safety
(idempotent uploads), CORS, restart recovery, error hygiene and the Space sync guard-rails."""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
FE = REPO / "frontend"
INTERNAL = {"/", "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect", "/assets"}


def _app(tmp_path: Path, comps=None):  # noqa: ANN001, ANN202
    from api.main import create_app
    from core.db import get_engine
    from core.orchestrator import Orchestrator
    from tests.test_api_e2e import FakeComponents

    comps = comps or FakeComponents(None)
    orc = Orchestrator(get_engine(tmp_path / "app.db"), comps, store_dir=tmp_path / "store", clock=lambda: dt.date(2026, 11, 25))
    return create_app(orchestrator=orc, serve_frontend=False), orc, comps


def _prefixes(app) -> dict[str, bool]:  # noqa: ANN001
    """first path segment -> has deeper paths"""
    out: dict[str, bool] = {}
    for r in app.routes:
        path = getattr(r, "path", "")
        if not path or path in INTERNAL or path.startswith(("/docs", "/assets")):
            continue
        seg = "/" + path.strip("/").split("/")[0]
        out[seg] = out.get(seg, False) or path.rstrip("/") != seg
    return out


# ------------------------------------------------------------------ proxies
def test_every_api_route_is_proxied_by_vercel_and_vite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_api_e2e import set_role_passwords

    set_role_passwords(monkeypatch)
    app, _, _ = _app(tmp_path)
    sources = {r["source"] for r in json.loads((FE / "vercel.json").read_text(encoding="utf-8"))["rewrites"]}
    vite = (FE / "vite.config.ts").read_text(encoding="utf-8")
    proxied = set(re.findall(r'"(/[a-z-]+)"', re.search(r"const proxied = \[(.*?)\]", vite).group(1)))
    missing_vercel, missing_vite = [], []
    for seg, deeper in _prefixes(app).items():
        exact_ok = seg in sources
        deep_ok = f"{seg}/:path*" in sources
        if seg in ("/healthz",) and seg in sources:
            continue
        has_exact_route = any(getattr(r, "path", "") == seg for r in app.routes)
        if (has_exact_route and not exact_ok) or (deeper and not deep_ok):
            missing_vercel.append(seg)
        if seg not in proxied and not any(seg.startswith(p) for p in proxied):
            missing_vite.append(seg)
    assert not missing_vercel, f"add Vercel rewrites for {missing_vercel} (frontend/vercel.json)"
    assert not missing_vite, f"add Vite dev proxies for {missing_vite} (frontend/vite.config.ts)"


def test_vercel_rewrites_target_one_https_backend() -> None:
    dests = {r["destination"].split("/")[2] for r in json.loads((FE / "vercel.json").read_text(encoding="utf-8"))["rewrites"]}
    assert len(dests) == 1 and next(iter(dests)).endswith(".hf.space")
    assert all(r["destination"].startswith("https://") for r in json.loads((FE / "vercel.json").read_text(encoding="utf-8"))["rewrites"])


SECRET_PAT = re.compile(r"hf_[A-Za-z0-9]{30,}|CHEQUECHECK_JWT_SECRET|CHEQUECHECK_PASSWORD|sk-[A-Za-z0-9]{20,}|BEGIN (RSA )?PRIVATE KEY")


def test_frontend_has_no_localhost_urls_or_secrets() -> None:
    files = [p for p in (FE / "src").rglob("*.ts*")]
    dist = FE / "dist"
    if dist.is_dir():
        files += list(dist.rglob("*.js")) + list(dist.rglob("*.html"))
    hits = []
    for p in files:
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"https?://(localhost|127\.0\.0\.1)", txt):
            hits.append(f"localhost in {p.relative_to(REPO)}")
        if SECRET_PAT.search(txt):
            hits.append(f"secret-like string in {p.relative_to(REPO)}")
    assert not hits, hits


# ------------------------------------------------------------------ idempotent uploads
def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    from tests.test_api_e2e import login, set_role_passwords

    set_role_passwords(monkeypatch)
    app, orc, comps = _app(tmp_path)
    c = TestClient(app)
    c.__enter__()
    c.headers.update(login(c, "bank_admin"))
    return c, orc, comps


def _post(c: TestClient, key: str | None, headers: dict | None = None):  # noqa: ANN202
    from tests.test_api_e2e import _png

    h = {**(headers or {}), **({"Idempotency-Key": key} if key else {})}
    return c.post("/cheques", headers=h, files={"file": ("c.png", _png(), "image/png")}, data={"mode": "presenting"})


def test_retried_upload_with_same_key_creates_one_cheque(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlmodel import Session, select

    from core.db import AuditLog, Cheque
    from tests.test_api_e2e import _wait

    c, orc, comps = _client(tmp_path, monkeypatch)
    try:
        r1 = _post(c, "retry-key-0001")
        r2 = _post(c, "retry-key-0001")
        assert r1.status_code == 202 and r2.status_code == 202
        assert r1.json()["id"] == r2.json()["id"] and r1.json()["duplicate"] is False and r2.json()["duplicate"] is True
        _wait(c, r1.json()["id"])
        assert comps.extractor.calls == 1  # processed once
        with Session(orc.engine) as s:
            assert len(s.exec(select(Cheque)).all()) == 1
            assert len(s.exec(select(AuditLog).where(AuditLog.action == "cheque.received")).all()) == 1
        assert _post(c, "retry-key-0002").json()["id"] != r1.json()["id"]  # a new key is a new cheque
        assert _post(c, "bad key!").status_code == 400
        assert _post(c, None).status_code == 202  # the header stays optional (API contract unchanged)
    finally:
        c.__exit__(None, None, None)


def test_concurrent_retries_still_create_one_cheque(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlmodel import Session, select

    from core.db import Cheque

    c, orc, _ = _client(tmp_path, monkeypatch)
    try:
        ids: list[str] = []
        ts = [threading.Thread(target=lambda: ids.append(_post(c, "same-key-concurrent").json()["id"])) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(set(ids)) == 1
        with Session(orc.engine) as s:
            assert len(s.exec(select(Cheque).where(Cheque.idempotency_key == "same-key-concurrent")).all()) == 1
    finally:
        c.__exit__(None, None, None)


def test_idempotency_keys_are_scoped_to_the_uploader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_api_e2e import login

    c, _, _ = _client(tmp_path, monkeypatch)
    try:
        a = _post(c, "shared-key-abc").json()["id"]
        b = _post(c, "shared-key-abc", headers=login(c, "uploader")).json()["id"]
        assert a != b  # another user's key can never return (or reveal) someone else's cheque
    finally:
        c.__exit__(None, None, None)


# ------------------------------------------------------------------ CORS
def test_cors_never_wildcard_and_none_closes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    from api.main import load_app_config

    monkeypatch.setenv("CHEQUECHECK_CORS", "*,https://chequecheck.example.app")
    assert load_app_config()["cors_origins"] == ["https://chequecheck.example.app"]
    monkeypatch.setenv("CHEQUECHECK_CORS", "none")
    assert load_app_config()["cors_origins"] == []


def test_cors_preflight_from_unknown_origin_gets_no_allow_header(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHEQUECHECK_CORS", "https://allowed.example.app")
    c, _, _ = _client(tmp_path, monkeypatch)
    try:
        bad = c.options("/cheques", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        good = c.options("/cheques", headers={"Origin": "https://allowed.example.app", "Access-Control-Request-Method": "POST"})
        assert "access-control-allow-origin" not in {k.lower() for k in bad.headers}
        assert good.headers.get("access-control-allow-origin") == "https://allowed.example.app"
    finally:
        c.__exit__(None, None, None)


# ------------------------------------------------------------------ restarts and failures
def test_cheque_interrupted_by_a_restart_is_resumed_not_left_or_approved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlmodel import Session, select

    from core.db import Actor, AuditLog, Cheque, DecisionRow
    from tests.test_api_e2e import _png, _wait, login, set_role_passwords

    set_role_passwords(monkeypatch)
    app, orc, _ = _app(tmp_path)
    cid = orc.submit(_png(), "c.png", "presenting", Actor("u1", "asha", "Asha Rao", "uploader"))  # stored, never processed
    with Session(orc.engine) as s:
        assert s.get(Cheque, cid).stage == "RECEIVED" and not s.exec(select(DecisionRow)).all()
    app2, orc2, _ = _app(tmp_path)  # "restart": a new app instance on the same database
    with TestClient(app2) as c:
        c.headers.update(login(c, "bank_admin"))
        res = _wait(c, cid)
        assert res["stage"] == "DECIDED" and res["decision"]["outcome"]
    with Session(orc2.engine) as s:
        assert s.exec(select(AuditLog).where(AuditLog.action == "cheque.resumed_after_restart")).first() is not None


def test_errors_never_expose_paths_or_traces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_api_e2e import login, set_role_passwords

    set_role_passwords(monkeypatch)
    app, orc, _ = _app(tmp_path)
    c = TestClient(app, raise_server_exceptions=False)  # what a real client receives
    c.__enter__()
    c.headers.update(login(c, "bank_admin"))
    try:
        def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
            raise RuntimeError(r"C:\secret\models\weights.pt not found; Traceback ...")
        monkeypatch.setattr(orc, "result", boom)
        r = c.get("/cheques/abc")
        assert r.status_code == 500 and r.json() == {"detail": "internal error"}
    finally:
        c.__exit__(None, None, None)


def test_missing_signature_model_reports_no_path(tmp_path: Path) -> None:
    from core.components import load_signature_component

    st: dict = {}
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "registry.json").write_text(json.dumps({"schema_version": "registry-1.1.0", "models": [{
        "id": "signature_verifier:x", "task": "signature_verifier", "version": "x", "status": "active",
        "file_path": str(tmp_path / "nowhere" / "best.pt"), "sha256": "0" * 64}]}), encoding="utf-8")
    assert load_signature_component(tmp_path / "models" / "registry.json", st) is None
    assert not st["signature"].ready and "nowhere" not in st["signature"].detail and ":\\" not in st["signature"].detail


def test_health_reports_storage_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHEQUECHECK_STORAGE", "ephemeral")
    c, _, _ = _client(tmp_path, monkeypatch)
    try:
        st = c.get("/health").json()["storage"]
        assert st["persistent"] is False and "EPHEMERAL" in st["note"]
    finally:
        c.__exit__(None, None, None)


# ------------------------------------------------------------------ Space sync guard-rails
def test_space_sync_plan_is_runtime_only() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("sync_hf_space", REPO / "scripts" / "sync_hf_space.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    try:
        files = mod.plan()
    except SystemExit as exc:  # active model weights not present on this machine
        pytest.skip(str(exc))
    keys = set(files)
    assert {"hf_app.py", "README.md", "requirements.txt", "api/main.py", "models/registry.json"} <= keys
    assert not [k for k in keys if k.startswith(("datasets/", "eval/", "tests/", "dataio/", "frontend/", "reports/", "cv_core/models/"))]
    assert not [k for k in keys if k.endswith((".db", ".env")) or "/store/" in k]
    leaks = [k for k, p in files.items() if p.suffix in (".py", ".yaml", ".json", ".md", ".txt")
             and re.search(r"[A-Za-z]:\\Users\\", p.read_text(encoding="utf-8", errors="ignore"))]
    assert not leaks, f"local paths in deployed files: {leaks}"


def test_api_docs_can_be_switched_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_api_e2e import set_role_passwords

    set_role_passwords(monkeypatch)
    monkeypatch.setenv("CHEQUECHECK_API_DOCS", "off")
    app, _, _ = _app(tmp_path)
    with TestClient(app) as c:
        assert c.get("/openapi.json").status_code == 404 and c.get("/docs").status_code == 404
        assert c.get("/healthz").status_code == 200


def test_crop_store_follows_the_data_dir() -> None:
    src = (REPO / "core" / "components.py").read_text(encoding="utf-8")
    assert 'os.environ.get("CHEQUECHECK_DATA_DIR")' in src and "store_dir=crop_store" in src
