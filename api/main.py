"""ChequeCheck V2 main API (port 8000). Every endpoint except /auth/login and /healthz requires a JWT;
role permissions are enforced here (server-side), see core/auth.py PERMISSIONS.

    POST /auth/login                         -> {token, role, username}
    POST /cheques            [upload]        multipart file + mode -> 202 {id}
    GET  /cheques/{id}       [read]          full result (fields, boxes, checks, decision, risk, review state)
    GET  /cheques/{id}/image [read]          stored image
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

from core.auth import AuthService, Principal, load_dotenv, require
from core.db import AuditLog, Cheque, get_engine, verify_chain
from core.logmask import install as install_log_masking
from core.orchestrator import TERMINAL, Orchestrator, UploadRejected
from core.ratelimit import RateLimiter
from core.review import CheckSubmission, ReviewService, ReviewSubmission

LOGGER = logging.getLogger("chequecheck.api")
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


class LoginIn(BaseModel):
    username: str
    password: str


def load_app_config(path: str | Path = Path(__file__).resolve().parents[1] / "config" / "app.yaml") -> dict:
    import yaml

    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if "version" not in cfg:
        raise ValueError("config/app.yaml must carry a version")
    env_cors = os.environ.get("CHEQUECHECK_CORS")
    if env_cors:
        cfg["cors_origins"] = [o.strip() for o in env_cors.split(",") if o.strip()]
    return cfg


def create_app(orchestrator: Orchestrator | None = None, db_path: str = "data/app.db",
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
            orc = Orchestrator(get_engine(db_path), comps, max_bytes=max_bytes, max_pdf_pages=int(cfg["upload"]["max_pdf_pages"]))
        state["orc"] = orc
        app.state.auth = AuthService(orc.engine)
        app.state.auth.seed_users()
        limit = checker_amount_limit_paise
        if limit is None:
            from validation.rules_base import load_rules_config

            limit = int(load_rules_config().get("review", {}).get("checker_amount_limit_paise", 1_00_000 * 100))
        state["review"] = ReviewService(orc, limit)
        yield
        orc.executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="ChequeCheck V2", version="2.0.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(cfg["cors_origins"]), allow_credentials=False,
                       allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])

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
        return {"token": token, "role": p.role, "username": p.username}

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/health")
    async def health(_: Principal = Depends(require("read"))) -> dict:
        comps = await run_in_threadpool(orc().components.health)
        with Session(orc().engine) as s:
            ok, _, msg = verify_chain(s)
        return {"status": "ok", "components": comps, "audit_chain": {"ok": ok, "detail": msg},
                "degraded": [k for k, v in comps.items() if not v["ready"]]}

    # ------------------------------------------------------------------ cheques
    @app.post("/cheques", status_code=202)
    async def submit(file: UploadFile = File(...), mode: str = Form("presenting"), p: Principal = Depends(require("upload"))) -> dict:
        if not limiter.allow(p.user_id):
            raise HTTPException(429, "too many uploads; try again shortly")
        data = await _read_limited(file)
        try:
            cid = await run_in_threadpool(orc().submit, data, file.filename or "", mode, p.username)
        except UploadRejected as exc:
            raise HTTPException(400, str(exc)) from None
        except Exception:
            LOGGER.exception("submit failed")
            raise HTTPException(500, "could not accept the file") from None
        orc().enqueue(cid)
        return {"id": cid, "status": "accepted", "events_token": request_events_token(p)}

    def request_events_token(p: Principal) -> str:
        return app.state.auth.issue(p, hours=0.25, scope="events")

    @app.get("/cheques/{cid}")
    async def get_cheque(cid: str, run: int = 0, _: Principal = Depends(require("read"))) -> dict:
        r = await run_in_threadpool(orc().result, cid, run)
        if r is None:
            raise HTTPException(404, "not found")
        return r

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
    async def report(cid: str, _: Principal = Depends(require("read"))) -> Response:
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
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="cheque_{cid}.pdf"'})

    @app.post("/cheques/{cid}/replay")
    async def replay(cid: str, _: Principal = Depends(require("admin"))) -> dict:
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
            return await run_in_threadpool(rsv().submit, cid, p.user_id, p.username, body)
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
            return await run_in_threadpool(rsv().check, cid, p.user_id, p.username, body)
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
                                "hash": r.hash, "prev_hash": r.prev_hash} for r in rows]}

    @app.get("/cheques")
    async def list_cheques(limit: int = 50, _: Principal = Depends(require("read"))) -> list[dict]:
        with Session(orc().engine) as s:
            rows = s.exec(select(Cheque).order_by(Cheque.created_at.desc()).limit(min(limit, 200))).all()  # type: ignore[union-attr]
            return [{"id": c.id, "created_at": c.created_at, "mode": c.mode, "stage": c.stage, "final_outcome": c.final_outcome}
                    for c in rows]

    # ------------------------------------------------------------------ legacy V1 endpoints
    @app.get("/audit")
    async def audit_log(limit: int = 200, _: Principal = Depends(require("audit"))) -> list[dict]:
        with Session(orc().engine) as s:
            rows = s.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))).all()  # type: ignore[union-attr]
            return [{"id": r.id, "at": r.at, "actor": r.actor, "action": r.action, "entity": r.entity, "hash": r.hash} for r in rows]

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
