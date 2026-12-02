"""Stage state machine for one cheque, persisted in SQLite.

RECEIVED -> QUALITY_OK -> PREPROCESSED -> DETECTED -> EXTRACTED -> VALIDATED -> DECIDED
(-> IN_REVIEW -> REVIEWED -> CHECKED). IQ-01 failure goes straight to DECIDED with RECAPTURE.

Stages are idempotent: each checks what is already persisted for the run and skips work that is
done, so ``run()`` can be retried after a crash and resumes. GPU work runs on a single-worker executor.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from sqlmodel import Session, delete, select

from core import quality
from core.db import Actor, Cheque, CheckResultRow, DecisionRow, FieldResult, audit, now, store_blob
from core.signature_check import signature_evidence
from cv_core.formats.identify import FORMATS
from cv_core.formats.identify import manual as fmt_manual
from cv_core.formats.identify import unavailable as fmt_unavailable
from cv_core.formats.profiles import profile_for
from cv_core.readers.base import ReadResult
from validation.engine import Decision, Risk, RulesEngine, decide, risk_band
from validation.explain import explain
from validation.rules_base import CheckResult, FieldView, QualityMetrics

LOGGER = logging.getLogger(__name__)
PIPELINE_VERSION = "v2-p4-1.0.0"
STAGES = ("RECEIVED", "QUALITY_OK", "PREPROCESSED", "DETECTED", "EXTRACTED", "VALIDATED", "DECIDED",
          "IN_REVIEW", "REVIEWED", "CHECKED")
TERMINAL = ("DECIDED", "IN_REVIEW", "REVIEWED", "CHECKED", "FAILED")
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAGIC = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"%PDF": ".pdf"}


class UploadRejected(ValueError):
    """Client-facing, generic message only."""


def sniff(data: bytes) -> str | None:
    return next((ext for magic, ext in MAGIC.items() if data.startswith(magic)), None)


MAX_PDF_PAGES = 4


def pdf_first_page_png(data: bytes, dpi: int = 300, max_pages: int = MAX_PDF_PAGES) -> bytes:
    """Render page 1 only. Documents with more than ``max_pages`` pages are refused."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.page_count == 0:
            raise UploadRejected("unreadable document")
        if doc.page_count > max_pages:
            raise UploadRejected("document has too many pages")
        return doc[0].get_pixmap(dpi=dpi).tobytes("png")


def field_views(rows: list[FieldResult]) -> dict[str, FieldView]:
    out: dict[str, FieldView] = {}
    for r in rows:
        rr = ReadResult.model_validate_json(r.provenance)
        det = next((s for s in rr.provenance if s.get("step") == "detect"), {})
        out[r.field] = FieldView(state=rr.state, value=rr.value_normalised, raw_text=rr.raw_text, confidence=rr.confidence,
                                 evidence=rr.evidence, source=det.get("source"))
    return out


def _candidates_for_review(cands: list[dict], per_source: int = 3, limit: int = 9) -> list[dict]:
    """Up to ``per_source`` candidates from EACH reading path (primary + secondary paths), so a reviewer sees the
    alternatives that were considered - same list-of-candidates shape as before."""
    out: list[dict] = []
    seen: dict[str, int] = {}
    for c in cands:
        src = str((c.get("meta") or {}).get("source", "primary"))
        if seen.get(src, 0) < per_source:
            seen[src] = seen.get(src, 0) + 1
            out.append(c)
        if len(out) >= limit:
            break
    return out


def _accepts(fn: object, name: str) -> bool:
    import inspect

    try:
        return name in inspect.signature(fn).parameters  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


class Orchestrator:
    def __init__(self, engine, components, rules: RulesEngine | None = None, store_dir: str | Path = "data/store",  # noqa: ANN001
                 clock: Callable[[], dt.date] = dt.date.today, max_bytes: int = MAX_UPLOAD_BYTES,
                 max_pdf_pages: int = MAX_PDF_PAGES) -> None:
        self.max_bytes, self.max_pdf_pages = max_bytes, max_pdf_pages
        self.engine = engine
        self.components = components
        self.rules = rules or RulesEngine()
        self.store_dir = Path(store_dir)
        self.clock = clock
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu-stage")  # single worker for GPU work
        self._submit_lock = threading.Lock()

    # ------------------------------------------------------------------ intake
    # ------------------------------------------------------------------ Phase 10: retries and restarts
    def find_by_idempotency_key(self, user_id: str | None, key: str) -> str | None:
        if not user_id:
            return None
        with Session(self.engine) as s:
            c = s.exec(select(Cheque).where(Cheque.idempotency_key == key, Cheque.uploaded_by_id == user_id)).first()
            return c.id if c else None

    def submit_once(self, data: bytes, filename: str, mode: str, actor: Actor, format_hint: str = "auto",
                    idempotency_key: str | None = None) -> tuple[str, bool]:
        """(cheque_id, created). The same uploader + key always maps to ONE cheque, even for concurrent retries."""
        if idempotency_key is None:
            return self.submit(data, filename, mode, actor, format_hint), True
        with self._submit_lock:
            existing = self.find_by_idempotency_key(actor.user_id, idempotency_key)
            if existing is not None:
                return existing, False
            return self.submit(data, filename, mode, actor, format_hint, idempotency_key=idempotency_key), True

    def resume_interrupted(self) -> list[str]:
        """At startup: cheques left in a non-terminal stage by a restart are processed again from where they stopped.
        Nothing is decided from partial work; each resumption is recorded."""
        with Session(self.engine) as s:
            stuck = [c.id for c in s.exec(select(Cheque).where(Cheque.stage.not_in(TERMINAL))).all()]  # type: ignore[attr-defined]
            for cid in stuck:
                c = s.get(Cheque, cid)
                audit(s, Actor.system("system:startup"), "cheque.resumed_after_restart", f"cheque:{cid}", {"stage": c.stage if c else None})
            s.commit()
        for cid in stuck:
            self.enqueue(cid)
        return stuck

    def submit(self, data: bytes, filename: str, mode: str, actor: Actor | str = "api", format_hint: str = "auto",
               idempotency_key: str | None = None) -> str:
        """``actor``: the authenticated uploader (API) - recorded as uploaded_by_id + a snapshot that later handlers
        (receiver, checker) never overwrite."""
        if isinstance(actor, str):
            actor = Actor.system(actor) if actor in ("api", "system") else Actor(None, actor, None, None, "unattributed")
        if mode not in ("presenting", "paying"):
            raise UploadRejected("invalid mode")
        if format_hint not in ("auto", *FORMATS):
            raise UploadRejected("invalid format")
        if len(data) > self.max_bytes:
            raise UploadRejected("file too large")
        kind = sniff(data)
        if kind is None or Path(filename or "").suffix.lower() not in (".png", ".jpg", ".jpeg", ".pdf"):
            raise UploadRejected("unsupported file type")
        orig_sha, _ = store_blob(data, kind, self.store_dir)
        if kind == ".pdf":
            try:
                data = pdf_first_page_png(data, max_pages=self.max_pdf_pages)  # page 1 only
            except UploadRejected:
                raise
            except Exception as exc:
                LOGGER.warning("pdf render failed: %s", type(exc).__name__)
                raise UploadRejected("unreadable document") from exc
            kind = ".png"
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise UploadRejected("unreadable image")
        sha, path = store_blob(data, kind, self.store_dir)
        with Session(self.engine) as s:
            c = Cheque(mode=mode, image_sha256=sha, image_path=str(path).replace("\\", "/"), original_filename_ext=Path(filename).suffix.lower(),
                       uploaded_by=actor.username, uploaded_by_id=actor.user_id, uploader_snapshot=json.dumps(actor.snapshot()),
                       idempotency_key=idempotency_key,
                       format_requested=format_hint,
                       image_width=img.shape[1], image_height=img.shape[0],
                       stage_history=json.dumps([{"stage": "RECEIVED", "at": now()}]))
            s.add(c)
            audit(s, actor, "cheque.received", f"cheque:{c.id}", {"image_sha256": sha, "original_sha256": orig_sha, "mode": mode,
                                                               "format_requested": format_hint, "file_type": kind})
            s.commit()
            return c.id

    def enqueue(self, cheque_id: str) -> Future:
        return self.executor.submit(self.run_safe, cheque_id)

    def run_safe(self, cheque_id: str, run: int = 0) -> None:
        try:
            self.run(cheque_id, run)
        except Exception as exc:  # details only in logs / DB, never to clients
            LOGGER.exception("processing failed for cheque %s", cheque_id)
            with Session(self.engine) as s:
                c = s.get(Cheque, cheque_id)
                if c is not None:
                    c.error = f"{type(exc).__name__}: {exc}"
                    self._advance(s, c, "FAILED")
                    s.commit()

    # ------------------------------------------------------------------ stages
    def _advance(self, s: Session, c: Cheque, stage: str, run: int = 0) -> None:
        hist = json.loads(c.stage_history)
        hist.append({"stage": stage, "at": now(), "run": run})
        c.stage_history = json.dumps(hist)
        if run == 0:
            c.stage = stage
        s.add(c)
        audit(s, "system", "cheque.stage", f"cheque:{c.id}", {"stage": stage, "run": run})

    def _versions(self) -> dict:
        return {"pipeline": PIPELINE_VERSION, "rules": self.rules.version, **self.components.versions()}

    def run(self, cheque_id: str, run: int = 0, replay: bool = False) -> Decision:
        with Session(self.engine) as s:
            c = s.get(Cheque, cheque_id)
            if c is None:
                raise KeyError(cheque_id)
            stage = c.stage if run == 0 else "RECEIVED"
            if run == 0 and stage in TERMINAL and stage != "FAILED":
                dec = s.exec(select(DecisionRow).where(DecisionRow.cheque_id == c.id, DecisionRow.run == 0)).first()
                if dec is not None:  # already decided: retries are no-ops (never re-decide a reviewed cheque)
                    return Decision(outcome=dec.outcome, step=dec.step, deciding_rule=dec.deciding_rule,  # type: ignore[arg-type]
                                    reasons=json.loads(dec.reasons), return_reasons=json.loads(dec.return_reasons),
                                    release_date=dec.release_date)
            if stage == "FAILED":
                stage = "RECEIVED" if c.quality is None else "QUALITY_OK"  # retry after failure resumes
            img = cv2.imread(c.image_path, cv2.IMREAD_COLOR)

            # QUALITY
            if stage == "RECEIVED" or c.quality is None:
                q = quality.measure(img)
                c.quality = q.model_dump_json()
                iq_rule = next(r for r in self.rules.rules if r.id == "IQ-01")
                iq = iq_rule.run(self.rules.context(c.mode, {}, self.clock(), q))  # IQ-01 only at this stage
                if iq.failed:
                    self._store_checks(s, c.id, run, [iq])
                    d = decide([iq], {}, Risk(band="medium", reasons=["not assessed"]), [])
                    self._store_decision(s, c, run, d, Risk(band="medium", reasons=["not assessed (recapture)"]))
                    self._advance(s, c, "DECIDED", run)
                    s.commit()
                    return d
                self._advance(s, c, "QUALITY_OK", run)
                s.commit()
                stage = "QUALITY_OK"
            q = QualityMetrics.model_validate_json(c.quality)

            # EXTRACTION (prepare -> detect -> read). Skipped if this run's fields already exist.
            rows = s.exec(select(FieldResult).where(FieldResult.cheque_id == c.id, FieldResult.run == run)).all()
            if stage in ("QUALITY_OK", "PREPROCESSED", "DETECTED") or not rows:
                s.exec(delete(FieldResult).where(FieldResult.cheque_id == c.id, FieldResult.run == run))  # type: ignore[call-overload]
                img_bytes = Path(c.image_path).read_bytes()
                if c.format_info is None:
                    self._identify_format(s, c, img)
                prof = self._fallback_profile(c)
                ex = self.components.extractor
                if prof is not None and _accepts(ex.extract, "fallback_profile"):
                    res = ex.extract(img, img_bytes, reference_date=self.clock(), fallback_profile=prof)
                else:  # CTS-2010 (and identifier unavailable): the original call, unchanged
                    res = ex.extract(img, img_bytes, reference_date=self.clock())
                self._advance(s, c, "PREPROCESSED", run)
                c.detections = json.dumps(res.detections)
                self._advance(s, c, "DETECTED", run)
                for name, r in res.fields.items():
                    s.add(FieldResult(cheque_id=c.id, run=run, field=name, state=r.state,
                                      value=json.dumps(r.value_normalised), raw_text=r.raw_text, confidence=r.confidence,
                                      calibration=r.calibration, provenance=r.model_dump_json()))
                c.extraction_meta = json.dumps({"timings_ms": res.timings_ms, "vram_peak_mb": res.vram_peak_mb,
                                                "versions": res.versions, "preprocessing": res.preprocessing,
                                                "input_sha256": res.input_sha256})
                self._advance(s, c, "EXTRACTED", run)
                s.commit()
                rows = s.exec(select(FieldResult).where(FieldResult.cheque_id == c.id, FieldResult.run == run)).all()

            return self._validate_and_decide(s, c, run, list(rows), q, record_presentation=not replay)

    def _validate_and_decide(self, s: Session, c: Cheque, run: int, rows: list[FieldResult], q: QualityMetrics | None,
                             record_presentation: bool) -> Decision:
        """VALIDATION + DECISION from persisted field rows (idempotent; also used after human corrections)."""
        fields = field_views(rows)
        sig_ev = None
        if c.mode == "paying":
            crop, src = self._signature_crop(rows)
            acc = fields.get("account_number")
            sig_ev = signature_evidence(getattr(self.components, "signature", None), crop,
                                        str(acc.value) if acc is not None and acc.usable else None, self.components.bank, src)
        dets = json.loads(c.detections) if c.detections else None
        geometry = None if dets is None else {f: {"box": d.get("box_in_original") or d.get("box"), "source": d.get("source")}
                                               for f, d in dets.items()}
        ctx = self.rules.context(c.mode, fields, self.clock(), q, self.components.bank, cheque_ref=c.id, signature=sig_ev,  # type: ignore[arg-type]
                                 cheque_format=json.loads(c.format_info) if c.format_info else None, geometry=geometry,
                                 image_size=(c.image_width, c.image_height) if c.image_width and c.image_height else None)
        checks = self.rules.run(ctx)
        self._store_checks(s, c.id, run, checks)
        self._advance(s, c, "VALIDATED", run)
        risk = risk_band(checks)
        crit = list(self.rules.cfg["critical_fields"][c.mode])
        d = decide(checks, fields, risk, crit)
        self._store_decision(s, c, run, d, risk)
        self._advance(s, c, "DECIDED", run)
        if record_presentation and c.mode == "paying" and d.outcome == "APPROVED":
            self._record_presentation(s, c, ctx.account_number(), ctx.cheque_number())
        s.commit()
        return d

    # ------------------------------------------------------------------ format (Phase 3)
    def _identify_format(self, s: Session, c: Cheque, img: np.ndarray) -> None:
        """Identify the layout format once (run 0). A format chosen at upload is recorded as MANUAL, attributed to the
        uploader, and the automatic prediction is kept as evidence. Never raises: failure -> status 'unavailable'."""
        ident = getattr(self.components, "format_identifier", None)
        try:
            auto = ident.identify(img) if ident is not None else fmt_unavailable("format identifier not loaded")
        except Exception as exc:  # noqa: BLE001 - identification must never stop processing
            LOGGER.exception("format identification failed")
            auto = fmt_unavailable(f"format identification failed: {type(exc).__name__}")
        res = fmt_manual(c.format_requested, auto) if c.format_requested in FORMATS else auto
        c.format, c.format_info = res.format, res.model_dump_json()
        s.add(c)
        if res.selection == "manual":  # the uploader's choice, made at upload time: attributed to the uploader
            audit(s, self._uploader(c), "cheque.format_selected", f"cheque:{c.id}",
                  {"format": res.format, "selected_at": "upload",
                   "automatic": {k: auto.model_dump().get(k) for k in ("format", "status", "layout", "similarity", "margin")}},
                  after={"format": res.format, "selection": "manual"})
        else:
            audit(s, "system", "cheque.format_identified", f"cheque:{c.id}",
                  {"format": res.format, "status": res.status, "layout": res.layout, "similarity": res.similarity,
                   "margin": res.margin, "index_version": res.index_version})

    @staticmethod
    def awaiting_review(s: Session, c: Cheque) -> bool:
        """Is a human review still owed? The base run's decision is NEEDS_REVIEW, OR the original run needed review and
        the base run only exists because someone set the format by hand: a manual format override can never take a
        cheque out of human review by itself (Phase 8)."""
        if c.final_outcome or c.stage not in ("DECIDED", "IN_REVIEW"):
            return False

        def outcome(run: int) -> str | None:
            d = s.exec(select(DecisionRow).where(DecisionRow.cheque_id == c.id, DecisionRow.run == run)).first()
            return d.outcome if d else None
        base = c.base_run or 0
        return outcome(base) == "NEEDS_REVIEW" or (base != 0 and outcome(0) == "NEEDS_REVIEW")

    @staticmethod
    def _uploader(c: Cheque) -> Actor:
        snap = json.loads(c.uploader_snapshot) if c.uploader_snapshot else None
        if snap:
            return Actor(snap.get("user_id"), snap.get("username") or "", snap.get("full_name"), snap.get("role"), snap.get("kind") or "individual")
        return Actor(None, c.uploaded_by or "unknown", None, None, "unattributed")

    def override_format(self, cheque_id: str, fmt: str, reason: str, actor: Actor) -> dict:
        """Phase 8: a person sets the format when automatic identification was uncertain (or wrong).

        Non-destructive: the original run stays as it was; the cheque is re-processed as a NEW run with the chosen
        format's profile, and reviewers work from that run (Cheque.base_run). The automatic prediction is kept as
        evidence and FM-01 still flags a manual choice that contradicts a confident automatic identification."""
        if fmt not in FORMATS:
            raise UploadRejected("invalid format")
        with Session(self.engine) as s:
            c = s.get(Cheque, cheque_id)
            if c is None:
                raise KeyError(cheque_id)
            if c.final_outcome or c.stage not in ("DECIDED", "IN_REVIEW"):
                raise UploadRejected("the format can only be changed before a review proposal is made")
            before = json.loads(c.format_info) if c.format_info else None
            prev_auto = (before or {}).get("automatic_prediction") if (before or {}).get("selection") == "manual" else before
            from cv_core.formats.identify import FormatResult

            auto = FormatResult.model_validate(prev_auto) if prev_auto else fmt_unavailable("no automatic prediction recorded")
            res = fmt_manual(fmt, auto)
            res.reasons = [f"format set manually after processing: {reason}"] + res.reasons
            c.format, c.format_info = res.format, res.model_dump_json()
            s.add(c)
            runs = [r.run for r in s.exec(select(DecisionRow).where(DecisionRow.cheque_id == cheque_id)).all()]
            new_run = max(runs) + 1 if runs else 1
            audit(s, actor, "cheque.format_override", f"cheque:{c.id}",
                  {"reason": reason, "reprocessed_as_run": new_run},
                  before={"format": (before or {}).get("format"), "status": (before or {}).get("status"),
                          "selection": (before or {}).get("selection"), "similarity": (before or {}).get("similarity")},
                  after={"format": fmt, "status": "manual", "selection": "manual"})
            s.commit()
        d = self.executor.submit(self.run, cheque_id, new_run, True).result()
        with Session(self.engine) as s:
            c = s.get(Cheque, cheque_id)
            assert c is not None
            c.base_run = new_run
            s.add(c)
            audit(s, Actor.system(), "cheque.base_run_set", f"cheque:{c.id}", {"run": new_run, "decision": d.outcome,
                                                                               "deciding_rule": d.deciding_rule})
            s.commit()
        return {"run": new_run, "decision": d.outcome, "deciding_rule": d.deciding_rule}

    @staticmethod
    def _fallback_profile(c: Cheque) -> object | None:
        info = json.loads(c.format_info) if c.format_info else {}
        if not info or info.get("status") == "unavailable":
            return None  # identifier unavailable: keep the original CTS-2010 behaviour (FM-01 reports not_checked)
        return profile_for(c.format or "unknown")

    def _record_presentation(self, s: Session, c: Cheque, acc: str | None, chq: str | None) -> None:
        if c.presentation_recorded or self.components.bank is None or not acc or not chq:
            return
        if self.components.bank.record_presentation(acc, chq, c.id):
            c.presentation_recorded = True
            s.add(c)
            audit(s, "system", "bank.presentation_recorded", f"cheque:{c.id}", {"cheque_no": chq})

    @staticmethod
    def _signature_crop(rows: list[FieldResult]) -> tuple[np.ndarray | None, str | None]:
        """Signature crop from the content-addressed store (provenance crop_path) + its source."""
        row = next((r for r in rows if r.field == "signature"), None)
        if row is None:
            return None, None
        rr = ReadResult.model_validate_json(row.provenance)
        det = next((s for s in rr.provenance if s.get("step") == "detect"), {})
        path = det.get("crop_path")
        if not path or not Path(path).is_file():
            return None, det.get("source")
        return cv2.imread(path, cv2.IMREAD_COLOR), det.get("source")

    def _store_checks(self, s: Session, cid: str, run: int, checks: list[CheckResult]) -> None:
        s.exec(delete(CheckResultRow).where(CheckResultRow.cheque_id == cid, CheckResultRow.run == run))  # type: ignore[call-overload]
        for c in checks:
            s.add(CheckResultRow(cheque_id=cid, run=run, rule_id=c.rule_id, outcome=c.outcome, requirement=c.requirement,
                                 hard=c.hard, reason=c.reason,
                                 details=json.dumps({**c.details, "depends_on": c.depends_on, "scope": c.scope,
                                                     "applicability": c.applicability, "inputs": c.inputs}, default=str)))

    def _store_decision(self, s: Session, c: Cheque, run: int, d: Decision, risk: Risk) -> None:
        s.exec(delete(DecisionRow).where(DecisionRow.cheque_id == c.id, DecisionRow.run == run))  # type: ignore[call-overload]
        s.add(DecisionRow(cheque_id=c.id, run=run, outcome=d.outcome, step=d.step, deciding_rule=d.deciding_rule,
                          reasons=json.dumps(d.reasons), return_reasons=json.dumps(d.return_reasons), release_date=d.release_date,
                          risk=risk.model_dump_json(), versions=json.dumps(self._versions())))
        audit(s, "system", "cheque.decision", f"cheque:{c.id}", {"run": run, "outcome": d.outcome, "deciding_rule": d.deciding_rule,
                                                                  "step": d.step, "versions": self._versions()})

    # ------------------------------------------------------------------ read models
    def result(self, cheque_id: str, run: int | None = None) -> dict | None:
        with Session(self.engine) as s:
            c = s.get(Cheque, cheque_id)
            if c is None:
                return None
            if run is None:
                run = 0
            fields = s.exec(select(FieldResult).where(FieldResult.cheque_id == c.id, FieldResult.run == run)).all()
            checks = s.exec(select(CheckResultRow).where(CheckResultRow.cheque_id == c.id, CheckResultRow.run == run)).all()
            dec = s.exec(select(DecisionRow).where(DecisionRow.cheque_id == c.id, DecisionRow.run == run)).first()
            dets = json.loads(c.detections) if c.detections else {}
            out_fields = {}
            for f in fields:
                rr = json.loads(f.provenance)
                out_fields[f.field] = {"state": f.state, "value": json.loads(f.value) if f.value else None, "raw_text": f.raw_text,
                                       "confidence": f.confidence, "calibration": f.calibration,
                                       # boxes in ORIGINAL image coordinates (the stored image the UI/PDF draw on)
                                       "box": (dets.get(f.field) or {}).get("box_in_original") or (dets.get(f.field) or {}).get("box"),
                                       "source": (dets.get(f.field) or {}).get("source"),
                                       "reasons": rr.get("reasons", []), "evidence": rr.get("evidence", []),
                                       "candidates": _candidates_for_review(rr.get("candidates", [])), "provenance": rr.get("provenance", []),
                                       "model_ids": rr.get("model_ids", [])}
            check_list = []
            for x in checks:
                det = json.loads(x.details)
                check_list.append({"rule_id": x.rule_id, "outcome": x.outcome, "requirement": x.requirement, "hard": x.hard,
                                   "reason": x.reason, "scope": det.get("scope", "universal"),
                                   "applicability": det.get("applicability", ""), "inputs": det.get("inputs", {}), "details": det})
            decision = None if dec is None else {"outcome": dec.outcome, "step": dec.step, "deciding_rule": dec.deciding_rule,
                                                 "reasons": json.loads(dec.reasons), "return_reasons": json.loads(dec.return_reasons),
                                                 "release_date": dec.release_date, "versions": json.loads(dec.versions)}
            fmt_info = json.loads(c.format_info) if c.format_info else None
            return {
                "id": c.id, "mode": c.mode, "stage": c.stage, "created_at": c.created_at, "run": run,
                "image": {"sha256": c.image_sha256, "width": c.image_width, "height": c.image_height},
                "quality": json.loads(c.quality) if c.quality else None,
                "fields": out_fields,
                "checks": check_list,
                "decision": decision,
                "explanation": explain(decision, check_list, out_fields, fmt_info),
                "risk": None if dec is None else json.loads(dec.risk),
                "failed": c.stage == "FAILED",
                "format": json.loads(c.format_info) if c.format_info else None,
                "format_requested": c.format_requested,
                "review": {"review_run": c.review_run, "proposed_outcome": c.proposed_outcome,
                           "checker_required": c.checker_required, "final_outcome": c.final_outcome,
                           "final_by": c.final_by, "final_at": c.final_at, "base_run": c.base_run,
                           "awaiting_review": self.awaiting_review(s, c)},
                # Phase 8: the uploader as recorded at upload time (None for cheques uploaded before attribution)
                "uploaded_by": json.loads(c.uploader_snapshot) if c.uploader_snapshot else
                               ({"username": c.uploaded_by, "attribution": "account name only"} if c.uploaded_by else None),
                "runs": sorted({r.run for r in s.exec(select(DecisionRow).where(DecisionRow.cheque_id == c.id)).all()}),
            }

    def stage_history(self, cheque_id: str) -> tuple[str, list[dict]] | None:
        with Session(self.engine) as s:
            c = s.get(Cheque, cheque_id)
            return None if c is None else (c.stage, json.loads(c.stage_history))

    def replay(self, cheque_id: str) -> dict:
        """Re-run every stage on the stored image as a new run; return a diff against run 0."""
        with Session(self.engine) as s:
            runs = [r.run for r in s.exec(select(DecisionRow).where(DecisionRow.cheque_id == cheque_id)).all()]
        if 0 not in runs:
            raise KeyError("original run not decided yet")
        new_run = max(runs) + 1
        self.executor.submit(self.run, cheque_id, new_run, True).result()
        a, b = self.result(cheque_id, 0), self.result(cheque_id, new_run)
        assert a is not None and b is not None
        fdiff = {f: {"before": {k: a["fields"].get(f, {}).get(k) for k in ("state", "value", "confidence")},
                     "after": {k: b["fields"].get(f, {}).get(k) for k in ("state", "value", "confidence")}}
                 for f in sorted(set(a["fields"]) | set(b["fields"]))
                 if any(a["fields"].get(f, {}).get(k) != b["fields"].get(f, {}).get(k) for k in ("state", "value", "confidence"))}
        ca = {c["rule_id"]: c["outcome"] for c in a["checks"]}
        cb = {c["rule_id"]: c["outcome"] for c in b["checks"]}
        va = (a["decision"] or {}).get("versions", {})
        vb = (b["decision"] or {}).get("versions", {})
        with Session(self.engine) as s:
            audit(s, Actor.system("system:replay"), "cheque.replay", f"cheque:{cheque_id}", {"run": new_run})
            s.commit()
        return {"cheque_id": cheque_id, "run": new_run,
                "version_changes": {k: {"before": va.get(k), "after": vb.get(k)} for k in sorted(set(va) | set(vb)) if va.get(k) != vb.get(k)},
                "note": "re-run and compare (current models): uses the currently loaded components and rules, not the "
                        "originally recorded versions; version_changes lists any that differ from the original run",
                "decision": {"before": (a["decision"] or {}).get("outcome"), "after": (b["decision"] or {}).get("outcome")},
                "fields_changed": fdiff,
                "checks_changed": {r: {"before": ca.get(r), "after": cb.get(r)} for r in sorted(set(ca) | set(cb)) if ca.get(r) != cb.get(r)}}

