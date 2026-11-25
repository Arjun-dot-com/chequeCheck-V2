"""Phase 7 hardening: rate limit, generic errors, PDF page cap, CORS allowlist, masking."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app, load_app_config
from core.ratelimit import RateLimiter
from core.report import mask_account
from tests.test_api_e2e import _png, login
from tests.test_roles_review import _make


def test_rate_limiter_window() -> None:
    t = [0.0]
    rl = RateLimiter(2, 10, clock=lambda: t[0])
    assert rl.allow("u") and rl.allow("u") and not rl.allow("u")
    assert rl.allow("other")
    t[0] = 10.5
    assert rl.allow("u")


@pytest.fixture()
def hard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    app, orc, comps = _make(tmp_path, monkeypatch, limit=1)
    cfg = load_app_config()
    cfg["rate_limit"] = {"uploads_per_window": 2, "window_s": 60}
    cfg["cors_origins"] = ["http://allowed.example"]
    app = create_app(orchestrator=orc, checker_amount_limit_paise=1, serve_frontend=False, app_config=cfg)
    with TestClient(app) as client:
        yield client, login(client, "uploader")


def test_upload_rate_limit(hard) -> None:  # noqa: ANN001
    client, h = hard
    codes = [client.post("/cheques", headers=h, files={"file": ("c.png", _png(), "image/png")}, data={"mode": "presenting"}).status_code
             for _ in range(3)]
    assert codes == [202, 202, 429]


def test_generic_validation_error_and_cors(hard) -> None:  # noqa: ANN001
    client, h = hard
    r = client.post("/auth/login", json={"user": "x"})
    assert r.status_code == 422 and r.json() == {"detail": "invalid request"}  # no schema internals leaked
    ok = client.options("/cheques", headers={"Origin": "http://allowed.example", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://allowed.example"
    bad = client.options("/cheques", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers


def test_unhandled_error_is_generic(hard, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    client, h = hard
    import core.orchestrator as o

    def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("secret internal path C:/x/y")

    monkeypatch.setattr(o.Orchestrator, "result", boom)
    client_noraise = TestClient(client.app, raise_server_exceptions=False)
    r = client_noraise.get("/cheques/abc", headers=h)
    assert r.status_code == 500 and r.json() == {"detail": "internal error"} and "secret" not in r.text


def test_pdf_page_cap(hard) -> None:  # noqa: ANN001
    import pymupdf

    client, h = hard
    doc = pymupdf.open()
    for _ in range(6):
        page = doc.new_page(width=572, height=260)
        page.insert_image(page.rect, stream=_png())
    r = client.post("/cheques", headers=h, files={"file": ("c.pdf", doc.tobytes(), "application/pdf")}, data={"mode": "presenting"})
    assert r.status_code == 400 and r.json()["detail"] == "document has too many pages"


def test_masking() -> None:
    from core.logmask import mask

    assert mask_account("account 123456789012 cheque 000105") == "account XXXXXXXX9012 cheque 000105"
    assert mask("a/c 91506102562502") == "a/c XXXXXXXXXX2502"


def test_gitignore_covers_sensitive_paths() -> None:
    gi = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8").splitlines()
    for needed in ("data/", "*.pt", ".env", "models/detector/", "models/signature/", "reports/**/*.png", "frontend/node_modules/"):
        assert needed in gi, needed
