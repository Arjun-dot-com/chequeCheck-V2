"""Main-app persistence (SQLModel, data/app.db) + append-only hash-chained audit log.

Images are content-addressed under data/store/<sha256>.<ext>; rows store the sha256.
The audit log is append-only: each row stores prev_hash and hash = sha256(prev_hash + canonical payload).
``verify_chain`` recomputes the chain and reports the first broken row. SQLite triggers refuse UPDATE and DELETE on the
audit table (Phase 8), so history cannot be edited even by code that bypasses ``audit()``.

Phase 8 (actor attribution): every new audit row records WHO acted - the user ID (primary reference) plus a snapshot of
their name and role AT THAT MOMENT - and the entity it concerns, with before/after values where something changed.
Hash version 2 covers all of these fields; rows written before Phase 8 keep verifying under version 1 and are shown as
"recorded by account name only" (their individual identity was never captured, and is never back-filled).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from pathlib import Path

from sqlmodel import Field, Session, SQLModel, create_engine, select

GENESIS = "0" * 64


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def new_id() -> str:
    return uuid.uuid4().hex


class Cheque(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    created_at: str = Field(default_factory=now)
    mode: str  # presenting | paying
    image_sha256: str = Field(index=True)
    image_path: str
    original_filename_ext: str = ""
    image_width: int | None = None
    image_height: int | None = None
    stage: str = "RECEIVED"
    stage_history: str = "[]"  # JSON [{stage, at}]
    quality: str | None = None  # JSON QualityMetrics
    detections: str | None = None  # JSON
    extraction_meta: str | None = None  # JSON (timings, vram, versions, preprocessing)
    error: str | None = None  # internal detail (never sent to clients)
    presentation_recorded: bool = False
    uploaded_by: str | None = None  # username (legacy); identity: uploaded_by_id
    uploaded_by_id: str | None = None  # Phase 8: user id of the uploader (never overwritten by later handlers)
    uploader_snapshot: str | None = None  # Phase 8: JSON {user_id, username, full_name, role} at upload time
    base_run: int | None = None  # Phase 8: run reviewers work from (re-processed run after a manual format override)
    idempotency_key: str | None = Field(default=None, index=True)  # Phase 10: client retry key, scoped to the uploader
    # cheque format (Phase 3): auto-identified or chosen at upload; full evidence in format_info (FormatResult JSON)
    format: str | None = None            # cts2010_synthetic | idrbt | unknown ; None = processed before Phase 3
    format_requested: str | None = None  # "auto" or the format chosen by the uploader
    format_info: str | None = None
    # human review (Phase 6)
    review_run: int | None = None  # run holding the reviewer's corrected fields + re-run decision
    proposed_outcome: str | None = None
    proposed_by: str | None = None
    checker_required: bool | None = None
    final_outcome: str | None = None  # human-confirmed outcome
    final_by: str | None = None  # username (legacy)
    final_by_id: str | None = None  # Phase 8
    final_at: str | None = None
    review_started_by_id: str | None = None  # Phase 8: who started the current review (accountability, not a lock)


class FieldResult(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    cheque_id: str = Field(index=True)
    run: int = 0  # 0 = original, n = replay n
    field: str
    state: str
    value: str | None = None  # JSON
    raw_text: str | None = None
    confidence: float | None = None
    calibration: str = "none"
    provenance: str = "{}"  # JSON (full ReadResult minus nothing)


class CheckResultRow(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    cheque_id: str = Field(index=True)
    run: int = 0
    rule_id: str
    outcome: str
    requirement: str
    hard: bool = False
    reason: str
    details: str = "{}"


class DecisionRow(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    cheque_id: str = Field(index=True)
    run: int = 0
    created_at: str = Field(default_factory=now)
    outcome: str
    step: int
    deciding_rule: str
    reasons: str = "[]"
    return_reasons: str = "[]"
    release_date: str | None = None
    risk: str = "{}"
    versions: str = "{}"  # pipeline / rules / thresholds / model versions


class Review(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    cheque_id: str = Field(index=True)
    user_id: str
    action: str
    notes: str = ""
    created_at: str = Field(default_factory=now)
    payload: str = "{}"  # JSON: corrections, proposal, run, ...
    username: str | None = None


USER_STATUSES = ("active", "disabled")
USER_KINDS = ("individual", "shared_role")


class User(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)  # the user ID: primary actor reference everywhere
    name: str = Field(index=True)  # username (login name)
    role: str = "reviewer"
    password_hash: str = ""
    # Phase 8 profile
    full_name: str | None = None
    email: str | None = None
    status: str = "active"  # active | disabled (disabled users cannot log in; their tokens stop working)
    kind: str = "individual"  # individual | shared_role (seeded role account: NOT an identifiable person)
    created_at: str | None = None
    created_by_id: str | None = None
    updated_at: str | None = None
    last_login_at: str | None = None


class AuditLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    at: str = Field(default_factory=now)
    actor: str  # username (or "system"); kept for compatibility
    action: str
    entity: str  # "<type>:<id>"
    payload: str  # canonical JSON (structured metadata)
    prev_hash: str
    hash: str
    # Phase 8 attribution (hash_v 2 covers them; NULL on rows written earlier = never recorded)
    hash_v: int | None = None
    event_id: str | None = None
    actor_id: str | None = None  # user ID - the primary actor reference
    actor_name: str | None = None  # full-name snapshot at the time of the event
    actor_role: str | None = None  # role snapshot at the time of the event
    actor_kind: str | None = None  # individual | shared_role | system
    entity_type: str | None = None
    entity_id: str | None = None
    before: str | None = None  # canonical JSON or NULL
    after: str | None = None  # canonical JSON or NULL


class Actor:
    """Who performed an action, built ONLY from the authenticated session (or the system itself).
    Never constructed from request bodies."""

    __slots__ = ("user_id", "username", "full_name", "role", "kind")

    def __init__(self, user_id: str | None, username: str, full_name: str | None, role: str | None, kind: str = "individual") -> None:
        self.user_id, self.username, self.full_name, self.role, self.kind = user_id, username, full_name, role, kind

    @classmethod
    def system(cls, what: str = "system") -> Actor:
        return cls(None, what, None, None, "system")

    @classmethod
    def of(cls, user: User) -> Actor:
        return cls(user.id, user.name, user.full_name, user.role, user.kind)

    @property
    def display(self) -> str:
        return self.full_name or self.username

    def snapshot(self) -> dict:
        return {"user_id": self.user_id, "username": self.username, "full_name": self.full_name, "role": self.role, "kind": self.kind}


def canonical(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _row_hash(prev_hash: str, at: str, actor: str, action: str, entity: str, payload: str) -> str:
    """Hash version 1 (rows written before Phase 8)."""
    return hashlib.sha256((prev_hash + canonical({"at": at, "actor": actor, "action": action, "entity": entity,
                                                  "payload": payload})).encode()).hexdigest()


def _row_hash_v2(row: AuditLog) -> str:
    """Hash version 2: also covers the actor identity snapshot, entity and before/after values."""
    return hashlib.sha256((row.prev_hash + canonical({
        "v": 2, "at": row.at, "actor": row.actor, "action": row.action, "entity": row.entity, "payload": row.payload,
        "event_id": row.event_id, "actor_id": row.actor_id, "actor_name": row.actor_name, "actor_role": row.actor_role,
        "actor_kind": row.actor_kind, "entity_type": row.entity_type, "entity_id": row.entity_id,
        "before": row.before, "after": row.after})).encode()).hexdigest()


def audit(session: Session, actor: Actor | str, action: str, entity: str, payload: dict,
          before: object = None, after: object = None) -> AuditLog:
    """Append one audit row (caller commits). Never updates or deletes.

    ``actor``: an Actor built from the authenticated session; a plain string is accepted only for system/legacy
    callers and is recorded WITHOUT an individual identity (actor_id NULL)."""
    if isinstance(actor, str):
        actor = Actor.system(actor) if actor in ("system", "api") else Actor(None, actor, None, None, "unattributed")
    last = session.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()  # type: ignore[union-attr]
    prev = last.hash if last else GENESIS
    etype, _, eid = entity.partition(":")
    row = AuditLog(at=now(), actor=actor.username, action=action, entity=entity, payload=canonical(payload), prev_hash=prev,
                   hash="", hash_v=2, event_id=new_id(), actor_id=actor.user_id, actor_name=actor.full_name,
                   actor_role=actor.role, actor_kind=actor.kind, entity_type=etype or None, entity_id=eid or None,
                   before=None if before is None else canonical(before), after=None if after is None else canonical(after))
    row.hash = _row_hash_v2(row)
    session.add(row)
    session.flush()
    return row


def verify_chain(session: Session) -> tuple[bool, int | None, str]:
    """(ok, first_bad_row_id, message)."""
    prev = GENESIS
    n = 0
    for row in session.exec(select(AuditLog).order_by(AuditLog.id)).all():  # type: ignore[arg-type]
        if row.prev_hash != prev:
            return False, row.id, f"row {row.id}: prev_hash does not match previous row"
        expect = _row_hash_v2(row) if row.hash_v == 2 else _row_hash(row.prev_hash, row.at, row.actor, row.action, row.entity, row.payload)
        if expect != row.hash:
            return False, row.id, f"row {row.id}: content does not match its hash"
        prev = row.hash
        n += 1
    return True, None, f"{n} rows verified"


_TEXT_DEFAULTS = {"payload": "'{}'", "password_hash": "''", "status": "'active'", "kind": "'individual'"}


def _ensure_columns(engine) -> None:  # noqa: ANN001
    """Tiny forward-only migration: add columns that newer model versions declare (SQLite ALTER TABLE ADD).
    Existing rows get NULL (= "not recorded") except where a neutral default is required (status/kind/payload)."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for model in (Cheque, Review, User, AuditLog):
            table = model.__tablename__  # type: ignore[attr-defined]
            have = {c["name"] for c in insp.get_columns(table)}
            for col in model.__table__.columns:  # type: ignore[attr-defined]
                if col.name not in have:
                    ddl = col.type.compile(engine.dialect)
                    default = _TEXT_DEFAULTS.get(col.name, "NULL")
                    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{col.name}" {ddl} DEFAULT {default}'))


def _append_only(engine) -> None:  # noqa: ANN001
    """Database-level guarantee: audit rows can be inserted, never changed or removed."""
    from sqlalchemy import text

    with engine.begin() as conn:
        for op in ("UPDATE", "DELETE"):
            conn.execute(text(f"CREATE TRIGGER IF NOT EXISTS auditlog_no_{op.lower()} BEFORE {op} ON auditlog "
                              f"BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END"))


def get_engine(path: str | Path = "data/app.db"):  # noqa: ANN201
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{Path(path).as_posix()}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine, tables=[t.__table__ for t in (Cheque, FieldResult, CheckResultRow, DecisionRow,  # type: ignore[attr-defined]
                                                                           Review, User, AuditLog)])
    _ensure_columns(engine)
    _append_only(engine)
    return engine


def store_blob(data: bytes, ext: str, store_dir: str | Path = "data/store") -> tuple[str, Path]:
    """Content-addressed write; returns (sha256, path). Idempotent."""
    sha = hashlib.sha256(data).hexdigest()
    d = Path(store_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{sha}{ext}"
    if not p.exists():
        p.write_bytes(data)
    return sha, p
