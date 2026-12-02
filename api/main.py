"""ChequeCheck V2 main API (port 8000). Every endpoint except /auth/login and /healthz requires a JWT;
role permissions are enforced here (server-side), see core/auth.py PERMISSIONS.

    POST /auth/login                         -> {token, role, username}
    POST /cheques            [upload]        multipart file + mode [+ format: auto|cts2010_synthetic|idrbt] -> 202 {id}
    GET  /cheques/{id}       [read]          full result (fields, boxes, checks, decision, risk, review state)
    GET  /cheques/{id}/image [read]          stored image
    GET  /cheques/{id}/canonical [read]      common field representation (Phase 4), ?run=n
    GET  /cheques/{id}/events?token=…        SSE stage updates (EventSource cannot send headers: short-lived token)
    GET  /cheques/{id}/report.pdf [read]     PDF report
    GET  /review-queue       [review]        NEEDS_REVIEW cheques, oldest first
    POST /cheques/{id}/review [review]       corrections + proposed outcome
    GET  /checker-queue      [check]         proposals awaiting a checker
    POST /cheques/{id}/check  [check]        approve / reject a proposal (different user from the reviewer)
    GET  /cheques/{id}/audit [audit]         per-cheque audit timeline + chain verification
    POST /cheques/{id}/replay [admin]        re-run and compare (current models), diff
    GET  /health             [read]          per-component readiness;  GET /healthz (public) liveness only
    POST /scan [admin], GET /audit [audit]   legacy V1 endpoints
  Phase 8 (identity & attribution; full reference: docs/API.md)
    GET  /me, GET /me/activity, POST /me/password                       own profile / activity / password
    GET  /users [users_read]; GET /users/{id} [users_read]; GET /users/{id}/activity [users_read]
    POST /users [users_admin]; POST /users/{id}/role|status|profile|password [users_admin]
    GET  /activity [users_read]                 attributed audit events (filters: actor_id, cheque_id, action)
    GET  /cheques/{id}/activity [read]          lifecycle: stages that occurred, each with person + time
    POST /cheques/{id}/format [format_override] manual format when identification is uncertain (re-processes)
    POST /cheques/{id}/review/start [review]    record who started the review
    POST /cheques/{id}/remarks [review|check]   review remark
Identity is ALWAYS the authenticated token's user (re-loaded from the database); request bodies cannot name an actor.

Clients only ever see generic error messages; details go to logs (account numbers masked).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlmodel import Session, select

from core.auth import PERMISSIONS, AuthService, Principal, load_dotenv, require
from core.db import AuditLog, Cheque, audit, get_engine, verify_chain
from core.logmask import install as install_log_masking
from core.orchestrator import TERMINAL, Orchestrator, UploadRejected
from core.ratelimit import RateLimiter
from core.review import CheckSubmission, RemarkSubmission, ReviewService, ReviewSubmission
from core.users import (OwnPasswordChange, PasswordReset, ProfileUpdate, RoleChange, StatusChange, UserCreate, UserError,
                        UserService, actor_view, event_view, lifecycle, query_events)

LOGGER = logging.getLogger("chequecheck.api")
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


class LoginIn(BaseModel):
    model_config = {"extra": "forbid"}
    username: str
    password: str


IDEMPOTENCY_KEY = __import__("re").compile(r"[A-Za-z0-9_-]{8,64}")


class FormatOverride(BaseModel):
    model_config = {"extra": "forbid"}
    format: str  # noqa: A003
    reason: str


def require_any(*perms: str):  # noqa: ANN201
    """Allowed if the role has ANY of the permissions (still server-side)."""
    roles = set().union(*(PERMISSIONS[x] for x in perms))
    PERMISSIONS.setdefault("|".join(perms), roles)
    return require("|".join(perms))


def load_app_config(path: str | Path = Path(__file__).resolve().parents[1] / "config" / "app.yaml") -> dict:
    import yaml

    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if "version" not in cfg:
        raise ValueError("config/app.yaml must carry a version")
    env_cors = os.environ.get("CHEQUECHECK_CORS")
    if env_cors:
        # "none": no cross-origin browser access at all (production behind the Vercel same-origin proxy)
        cfg["cors_origins"] = [] if env_cors.strip().lower() == "none" else [o.strip() for o in env_cors.split(",") if o.strip()]
    wild = [o for o in cfg["cors_origins"] if "*" in o]
    if wild:  # authenticated API: never a wildcard origin
        LOGGER.error("wildcard CORS origin(s) %s refused; list explicit origins instead", wild)
        cfg["cors_origins"] = [o for o in cfg["cors_origins"] if "*" not in o]
    return cfg


def data_dir() -> Path:
    """Where the database and stored images live. CHEQUECHECK_DATA_DIR (e.g. /data on Hugging Face persistent
    storage); default ./data. Only this directory needs to survive restarts."""
    return Path(os.environ.get("CHEQUECHECK_DATA_DIR") or "data")


def storage_status() -> dict:
    d = data_dir()
    declared = os.environ.get("CHEQUECHECK_STORAGE", "").strip().lower()  # set by the deployment wrapper
    persistent = None if not declared else declared == "persistent"
    note = {True: "persistent: users, cheques and audit history survive restarts",
            False: "EPHEMERAL: users, cheques and the audit log are lost when the server restarts",
            None: "not declared by the deployment"}[persistent]
    return {"data_dir_configured": bool(os.environ.get("CHEQUECHECK_DATA_DIR")), "persistent": persistent, "note": note,
            "writable": os.access(d if d.exists() else d.parent if d.parent.exists() else Path("."), os.W_OK)}


def create_app(orchestrator: Orchestrator | None = None, db_path: str | None = None,
               checker_amount_limit_paise: int | None = None, serve_frontend: bool = True,
               app_config: dict | None = None) -> FastAPI:
    load_dotenv()
    cfg = app_config or load_app_config()
    max_bytes = int(cfg["upload"]["max_bytes"])
    limiter = RateLimiter(int(cfg["rate_limit"]["uploads_per_window"]), float(cfg["rate_limit"]["window_s"]))
    state: dict[str, object] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # noqa: ANN202
        install_log_masking()
        if orchestrator is not None:
            orc = orchestrator
        else:
            from core.components import Components
            from validation.rules_base import load_rules_config

            rc = load_rules_config()
            url = os.environ.get("MOCK_BANK_URL", rc["mock_bank"]["base_url"])
            comps = await run_in_threadpool(Components.load, "models/registry.json", url, float(rc["mock_bank"]["timeout_s"]))
            d = data_dir()
            orc = Orchestrator(get_engine(db_path or d / "app.db"), comps, store_dir=d / "store", max_bytes=max_bytes,
                               max_pdf_pages=int(cfg["upload"]["max_pdf_pages"]))
        state["orc"] = orc
        # cheques left mid-pipeline by a restart are resumed (never left 'processing' forever, never half-decided)
        resumed = orc.resume_interrupted()
        if resumed:
            LOGGER.warning("resumed %d cheque(s) interrupted by a restart", len(resumed))
        app.state.auth = AuthService(orc.engine)
        app.state.auth.seed_users()
        limit = checker_amount_limit_paise
        if limit is None:
            from validation.rules_base import load_rules_config

            limit = int(load_rules_config().get("review", {}).get("checker_amount_limit_paise", 1_00_000 * 100))
        state["review"] = ReviewService(orc, limit)
        state["users"] = UserService(orc.engine)
        yield
        orc.executor.shutdown(wait=False, cancel_futures=True)

    # CHEQUECHECK_API_DOCS=off (production): no /docs, /redoc or /openapi.json - the schema is not secret, but there is
    # no reason to publish the full endpoint list of a banking back office to the internet.
    docs = os.environ.get("CHEQUECHECK_API_DOCS", "on").strip().lower() not in ("off", "0", "false", "no")
    app = FastAPI(title="ChequeCheck V2", version="2.0.0", lifespan=lifespan,
                  **({} if docs else {"docs_url": None, "redoc_url": None, "openapi_url": None}))
    app.add_middleware(CORSMiddleware, allow_origins=list(cfg["cors_origins"]), allow_credentials=False,
                       allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type", "Idempotency-Key"])

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        LOGGER.info("validation error on %s %s: %s", request.method, request.url.path, exc.errors()[:3])
        return JSONResponse({"detail": "invalid request"}, status_code=422)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        LOGGER.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "internal error"}, status_code=500)

    def orc() -> Orchestrator:
        return state["orc"]  # type: ignore[return-value]

    def rsv() -> ReviewService:
        return state["review"]  # type: ignore[return-value]

    def usv() -> UserService:
        return state["users"]  # type: ignore[return-value]

    async def _read_limited(upload: UploadFile) -> bytes:
        data = await upload.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise HTTPException(413, f"file too large (max {max_bytes // (1024 * 1024)} MB)")
        return data

    def _exists(cid: str) -> None:
        if orc().stage_history(cid) is None:
            raise HTTPException(404, "not found")

    # ------------------------------------------------------------------ auth / health
    @app.post("/auth/login")
    async def login(body: LoginIn, request: Request) -> dict:
        res = await run_in_threadpool(request.app.state.auth.login, body.username, body.password)
        if res is None:
            raise HTTPException(401, "invalid credentials")
        token, p = res
        return {"token": token, "role": p.role, "username": p.username, "user_id": p.user_id, "full_name": p.full_name,
                "kind": p.kind}

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/health")
    async def health(_: Principal = Depends(require("read"))) -> dict:
        comps = await run_in_threadpool(orc().components.health)
        with Session(orc().engine) as s:
            ok, _, msg = verify_chain(s)
        return {"status": "ok", "components": comps, "audit_chain": {"ok": ok, "detail": msg},
                "degraded": [k for k, v in comps.items() if not v["ready"]], "storage": storage_status()}

    # ------------------------------------------------------------------ cheques
    @app.post("/cheques", status_code=202)
    async def submit(request: Request, file: UploadFile = File(...), mode: str = Form("presenting"), format: str = Form("auto"),  # noqa: A002
                     p: Principal = Depends(require("upload"))) -> dict:
        # Idempotency-Key (optional): a retried upload (cold start, timeout, network drop) returns the ORIGINAL
        # cheque - no second processing, no second audit event. Keys are scoped to the authenticated uploader.
        key = (request.headers.get("Idempotency-Key") or "").strip() or None
        if key is not None and not IDEMPOTENCY_KEY.fullmatch(key):
            raise HTTPException(400, "invalid Idempotency-Key")
        if key is not None:
            existing = await run_in_threadpool(orc().find_by_idempotency_key, p.user_id, key)
            if existing is not None:
                return {"id": existing, "status": "accepted", "duplicate": True, "events_token": request_events_token(p)}
        if not limiter.allow(p.user_id):
            raise HTTPException(429, "too many uploads; try again shortly")
        data = await _read_limited(file)
        try:
            cid, created = await run_in_threadpool(orc().submit_once, data, file.filename or "", mode, p.actor(), format, key)
        except UploadRejected as exc:
            raise HTTPException(400, str(exc)) from None
        except Exception:
            LOGGER.exception("submit failed")
            raise HTTPException(500, "could not accept the file") from None
        if created:
            orc().enqueue(cid)
        return {"id": cid, "status": "accepted", "duplicate": not created, "events_token": request_events_token(p)}

    def request_events_token(p: Principal) -> str:
        return app.state.auth.issue(p, hours=0.25, scope="events")

    @app.get("/cheques/{cid}")
    async def get_cheque(cid: str, run: int = 0, _: Principal = Depends(require("read"))) -> dict:
        r = await run_in_threadpool(orc().result, cid, run)
        if r is None:
            raise HTTPException(404, "not found")
        return r

    @app.get("/cheques/{cid}/canonical")
    async def get_canonical(cid: str, run: int = 0, _: Principal = Depends(require("read"))) -> dict:
        """Common field representation (Phase 4): same 17 fields for every format, with status and provenance."""
        from core.canonical import from_db

        with Session(orc().engine) as s:
            rec = await run_in_threadpool(from_db, s, cid, run)
        if rec is None:
            raise HTTPException(404, "not found")
        return rec.model_dump()

    @app.get("/cheques/{cid}/image")
    async def get_image(cid: str, _: Principal = Depends(require("read"))) -> FileResponse:
        with Session(orc().engine) as s:
            c = s.get(Cheque, cid)
            if c is None or not Path(c.image_path).is_file():
                raise HTTPException(404, "not found")
            return FileResponse(c.image_path)

    @app.post("/auth/events-token")
    async def events_token(p: Principal = Depends(require("read"))) -> dict:
        return {"token": request_events_token(p)}

    @app.get("/cheques/{cid}/events")
    async def events(cid: str, token: str, request: Request) -> StreamingResponse:
        if request.app.state.auth.decode(token, scope="events") is None:
            raise HTTPException(401, "not authenticated")
        _exists(cid)

        async def gen():  # noqa: ANN202
            sent = 0
            for _ in range(1200):  # <= ~10 minutes
                st = orc().stage_history(cid)
                if st is None:
                    break
                stage, hist = st
                for h in hist[sent:]:
                    yield f"event: stage\ndata: {json.dumps(h)}\n\n"
                sent = len(hist)
                if stage in TERMINAL:
                    yield f"event: done\ndata: {json.dumps({'stage': stage})}\n\n"
                    break
                await asyncio.sleep(0.5)

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/cheques/{cid}/report.pdf")
    async def report(cid: str, p: Principal = Depends(require("read"))) -> Response:
        from core.report import build_report

        r = await run_in_threadpool(orc().result, cid, 0)
        if r is None:
            raise HTTPException(404, "not found")
        with Session(orc().engine) as s:
            c = s.get(Cheque, cid)
            assert c is not None
            ok, _, msg = verify_chain(s)
            if c.review_run is not None:  # show the reviewed run's fields/checks, keep the original decision visible
                rr = orc().result(cid, c.review_run)
                if rr is not None:
                    r = {**rr, "decision": {**(rr.get("decision") or {}),
                                            "reasons": [f"[after human corrections, run {c.review_run}] {x}" for x in (rr.get("decision") or {}).get("reasons", [])]
                                            + [f"[original system decision] {r['decision']['outcome']} via {r['decision']['deciding_rule']}"]}}
            image_path = c.image_path
        try:
            pdf = await run_in_threadpool(build_report, r, image_path, rsv().history(cid), (ok, msg))
        except Exception:
            LOGGER.exception("report failed")
            raise HTTPException(500, "report generation failed") from None
        with Session(orc().engine) as s:
            audit(s, p.actor(), "report.exported", f"cheque:{cid}", {"format": "pdf", "run": r.get("run")})
            s.commit()
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="cheque_{cid}.pdf"'})

    @app.post("/cheques/{cid}/replay")
    async def replay(cid: str, p: Principal = Depends(require("admin"))) -> dict:
        _exists(cid)
        with Session(orc().engine) as s:
            audit(s, p.actor(), "cheque.replay_requested", f"cheque:{cid}", {})
            s.commit()
        try:
            return await run_in_threadpool(orc().replay, cid)
        except KeyError:
            raise HTTPException(404, "not found or not decided yet") from None
        except Exception:
            LOGGER.exception("re-run and compare failed")
            raise HTTPException(500, "re-run and compare failed") from None

    # ------------------------------------------------------------------ review / maker-checker
    @app.get("/review-queue")
    async def review_queue(_: Principal = Depends(require("review"))) -> list[dict]:
        return await run_in_threadpool(rsv().review_queue)

    @app.post("/cheques/{cid}/review")
    async def review(cid: str, body: ReviewSubmission, p: Principal = Depends(require("review"))) -> dict:
        try:
            return await run_in_threadpool(rsv().submit, cid, p.actor(), body)
        except KeyError:
            raise HTTPException(404, "not found") from None
        except UploadRejected as exc:
            raise HTTPException(409, str(exc)) from None

    @app.get("/checker-queue")
    async def checker_queue(_: Principal = Depends(require("check"))) -> list[dict]:
        return await run_in_threadpool(rsv().checker_queue)

    @app.post("/cheques/{cid}/check")
    async def check(cid: str, body: CheckSubmission, p: Principal = Depends(require("check"))) -> dict:
        try:
            return await run_in_threadpool(rsv().check, cid, p.actor(), body)
        except KeyError:
            raise HTTPException(404, "not found") from None
        except UploadRejected as exc:
            raise HTTPException(409, str(exc)) from None

    @app.get("/cheques/{cid}/review-history")
    async def review_history(cid: str, _: Principal = Depends(require("read"))) -> list[dict]:
        _exists(cid)
        return await run_in_threadpool(rsv().history, cid)

    @app.get("/cheques/{cid}/audit")
    async def cheque_audit(cid: str, _: Principal = Depends(require("audit"))) -> dict:
        _exists(cid)
        with Session(orc().engine) as s:
            ok, bad, msg = verify_chain(s)
            rows = s.exec(select(AuditLog).where(AuditLog.entity == f"cheque:{cid}").order_by(AuditLog.id)).all()  # type: ignore[arg-type]
            return {"chain": {"ok": ok, "first_bad_row": bad, "detail": msg},
                    "events": [{"id": r.id, "at": r.at, "actor": r.actor, "action": r.action, "payload": json.loads(r.payload),
                                "hash": r.hash, "prev_hash": r.prev_hash, "event_id": r.event_id, "actor_detail": actor_view(r),
                                "before": json.loads(r.before) if r.before else None,
                                "after": json.loads(r.after) if r.after else None} for r in rows]}

    @app.get("/cheques")
    async def list_cheques(limit: int = 50, _: Principal = Depends(require("read"))) -> list[dict]:
        with Session(orc().engine) as s:
            rows = s.exec(select(Cheque).order_by(Cheque.created_at.desc()).limit(min(limit, 200))).all()  # type: ignore[union-attr]
            return [{"id": c.id, "created_at": c.created_at, "mode": c.mode, "stage": c.stage, "final_outcome": c.final_outcome,
                     "format": c.format, "uploaded_by": json.loads(c.uploader_snapshot) if c.uploader_snapshot else
                     ({"username": c.uploaded_by, "attribution": "account name only"} if c.uploaded_by else None)}
                    for c in rows]

    # ------------------------------------------------------------------ legacy V1 endpoints
    @app.get("/audit")
    async def audit_log(limit: int = 200, _: Principal = Depends(require("audit"))) -> list[dict]:
        with Session(orc().engine) as s:
            rows = s.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))).all()  # type: ignore[union-attr]
            return [{"id": r.id, "at": r.at, "actor": r.actor, "action": r.action, "entity": r.entity, "hash": r.hash,
                     "actor_detail": actor_view(r)} for r in rows]

    # ------------------------------------------------------------------ Phase 8: identity, users, activity
    def _user_error(fn, *a):  # noqa: ANN001, ANN202
        try:
            return fn(*a)
        except UserError as exc:
            raise HTTPException(400, str(exc)) from None
        except KeyError:
            raise HTTPException(404, "not found") from None

    @app.get("/me")
    async def me(p: Principal = Depends(require("read"))) -> dict:
        prof = await run_in_threadpool(usv().get, p.user_id)
        return {**(prof or {}), "permissions": sorted(k for k, v in PERMISSIONS.items() if p.role in v and "|" not in k)}

    @app.get("/me/activity")
    async def my_activity(limit: int = 200, p: Principal = Depends(require("read"))) -> list[dict]:
        return await run_in_threadpool(lambda: query_events(orc().engine, actor_id=p.user_id, limit=limit))

    @app.post("/me/password")
    async def my_password(body: OwnPasswordChange, p: Principal = Depends(require("read"))) -> dict:
        await run_in_threadpool(_user_error, usv().change_own_password, p.actor(), body)
        return {"status": "changed"}

    @app.get("/users")
    async def list_users(_: Principal = Depends(require("users_read"))) -> list[dict]:
        return await run_in_threadpool(usv().list)

    @app.post("/users", status_code=201)
    async def create_user(body: UserCreate, p: Principal = Depends(require("users_admin"))) -> dict:
        return await run_in_threadpool(_user_error, usv().create, p.actor(), body)

    @app.get("/users/{uid}")
    async def get_user(uid: str, _: Principal = Depends(require("users_read"))) -> dict:
        prof = await run_in_threadpool(usv().get, uid)
        if prof is None:
            raise HTTPException(404, "not found")
        return prof

    @app.get("/users/{uid}/activity")
    async def user_activity(uid: str, limit: int = 500, _: Principal = Depends(require("users_read"))) -> dict:
        prof = await run_in_threadpool(usv().get, uid)
        if prof is None:
            raise HTTPException(404, "not found")
        return {"user": prof, "events": await run_in_threadpool(lambda: query_events(orc().engine, actor_id=uid, limit=limit))}

    @app.post("/users/{uid}/role")
    async def user_role(uid: str, body: RoleChange, p: Principal = Depends(require("users_admin"))) -> dict:
        return await run_in_threadpool(_user_error, usv().set_role, p.actor(), uid, body)

    @app.post("/users/{uid}/status")
    async def user_status(uid: str, body: StatusChange, p: Principal = Depends(require("users_admin"))) -> dict:
        return await run_in_threadpool(_user_error, usv().set_status, p.actor(), uid, body)

    @app.post("/users/{uid}/profile")
    async def user_profile(uid: str, body: ProfileUpdate, p: Principal = Depends(require("users_admin"))) -> dict:
        return await run_in_threadpool(_user_error, usv().update_profile, p.actor(), uid, body)

    @app.post("/users/{uid}/password")
    async def user_password(uid: str, body: PasswordReset, p: Principal = Depends(require("users_admin"))) -> dict:
        return await run_in_threadpool(_user_error, usv().reset_password, p.actor(), uid, body)

    @app.get("/activity")
    async def activity(actor_id: str | None = None, cheque_id: str | None = None, action: str | None = None, limit: int = 500,
                       before_id: int | None = None, _: Principal = Depends(require("users_read"))) -> list[dict]:
        return await run_in_threadpool(lambda: query_events(orc().engine, actor_id=actor_id, action=action, limit=limit, before_id=before_id,
                                                            entity=f"cheque:{cheque_id}" if cheque_id else None))

    @app.get("/cheques/{cid}/activity")
    async def cheque_activity(cid: str, _: Principal = Depends(require("read"))) -> dict:
        lc = await run_in_threadpool(lifecycle, orc().engine, cid)
        if lc is None:
            raise HTTPException(404, "not found")
        return lc

    @app.post("/cheques/{cid}/format")
    async def override_format(cid: str, body: FormatOverride, p: Principal = Depends(require("format_override"))) -> dict:
        if len(body.reason.strip()) < 3:
            raise HTTPException(400, "a reason is required")
        try:
            return await run_in_threadpool(orc().override_format, cid, body.format, body.reason.strip(), p.actor())
        except KeyError:
            raise HTTPException(404, "not found") from None
        except UploadRejected as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/cheques/{cid}/review/start")
    async def start_review(cid: str, p: Principal = Depends(require("review"))) -> dict:
        try:
            return await run_in_threadpool(rsv().start, cid, p.actor())
        except KeyError:
            raise HTTPException(404, "not found") from None
        except UploadRejected as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/cheques/{cid}/remarks", status_code=201)
    async def add_remark(cid: str, body: RemarkSubmission, p: Principal = Depends(require_any("review", "check"))) -> dict:
        try:
            return await run_in_threadpool(rsv().remark, cid, p.actor(), body)
        except KeyError:
            raise HTTPException(404, "not found") from None

    @app.post("/scan")
    async def legacy_scan(file: UploadFile = File(...), reference_signature: UploadFile | None = File(default=None),
                          reference_amount: UploadFile | None = File(default=None),
                          _: Principal = Depends(require("admin"))) -> JSONResponse:
        """V1 legacy adapter: synchronous extraction, V1 response shape (no hard-coded confidences)."""
        from cv_core.pipeline import ChequeProcessingPipeline

        paths: list[Path] = []
        try:
            def save(u: UploadFile | None, data: bytes | None) -> str | None:
                if u is None or data is None:
                    return None
                ext = Path(u.filename or "").suffix.lower()
                if ext not in (".png", ".jpg", ".jpeg", ".pdf"):
                    raise HTTPException(400, "unsupported file type")
                fd, p = tempfile.mkstemp(suffix=ext)
                os.close(fd)
                Path(p).write_bytes(data)
                paths.append(Path(p))
                return p

            main = save(file, await _read_limited(file))
            sig = save(reference_signature, await _read_limited(reference_signature)) if reference_signature else None
            _ = reference_amount  # accepted for V1-frontend compatibility; the amount-image SNN check was removed (EX-01/AC-05)
            pipe = state.setdefault("legacy", ChequeProcessingPipeline(  # type: ignore[arg-type]
                extractor=orc().components.extractor, signature_verifier=getattr(orc().components, "signature", None)))
            result = await run_in_threadpool(lambda: orc().executor.submit(pipe.process_cheque, main, sig).result())  # type: ignore[union-attr]
            return JSONResponse(result)
        except HTTPException:
            raise
        except Exception:
            LOGGER.exception("legacy scan failed")
            raise HTTPException(500, "processing failed") from None
        finally:
            for p in paths:
                p.unlink(missing_ok=True)

    # ------------------------------------------------------------------ front end (production build)
    if serve_frontend and (FRONTEND_DIST / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()  # models load in the lifespan (on startup), not at import
