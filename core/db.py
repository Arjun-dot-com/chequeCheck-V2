"""Main-app persistence (SQLModel, data/app.db) + append-only hash-chained audit log.

Images are content-addressed under data/store/<sha256>.<ext>; rows store the sha256.
The audit log is append-only: each row stores prev_hash and hash = sha256(prev_hash + canonical payload).
``verify_chain`` recomputes the chain and reports the first broken row.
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
    uploaded_by: str | None = None
    # human review (Phase 6)
    review_run: int | None = None  # run holding the reviewer's corrected fields + re-run decision
    proposed_outcome: str | None = None
    proposed_by: str | None = None
    checker_required: bool | None = None
    final_outcome: str | None = None  # human-confirmed outcome
    final_by: str | None = None
    final_at: str | None = None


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


class User(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    name: str = Field(index=True)  # username
    role: str = "reviewer"
    password_hash: str = ""


class AuditLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    at: str = Field(default_factory=now)
    actor: str
    action: str
    entity: str
    payload: str  # canonical JSON
    prev_hash: str
    hash: str


def canonical(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _row_hash(prev_hash: str, at: str, actor: str, action: str, entity: str, payload: str) -> str:
    return hashlib.sha256((prev_hash + canonical({"at": at, "actor": actor, "action": action, "entity": entity,
                                                  "payload": payload})).encode()).hexdigest()


def audit(session: Session, actor: str, action: str, entity: str, payload: dict) -> AuditLog:
    """Append one audit row (caller commits). Never updates or deletes."""
    last = session.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()  # type: ignore[union-attr]
    prev = last.hash if last else GENESIS
    at = now()
    p = canonical(payload)
    row = AuditLog(at=at, actor=actor, action=action, entity=entity, payload=p, prev_hash=prev,
                   hash=_row_hash(prev, at, actor, action, entity, p))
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
        if _row_hash(row.prev_hash, row.at, row.actor, row.action, row.entity, row.payload) != row.hash:
            return False, row.id, f"row {row.id}: content does not match its hash"
        prev = row.hash
        n += 1
    return True, None, f"{n} rows verified"


def _ensure_columns(engine) -> None:  # noqa: ANN001
    """Tiny forward-only migration: add columns that newer model versions declare (SQLite ALTER TABLE ADD)."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for model in (Cheque, Review, User):
            table = model.__tablename__  # type: ignore[attr-defined]
            have = {c["name"] for c in insp.get_columns(table)}
            for col in model.__table__.columns:  # type: ignore[attr-defined]
                if col.name not in have:
                    ddl = col.type.compile(engine.dialect)
                    default = "''" if col.name in ("payload", "password_hash") else "NULL"
                    if col.name == "payload":
                        default = "'{}'"
                    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{col.name}" {ddl} DEFAULT {default}'))


def get_engine(path: str | Path = "data/app.db"):  # noqa: ANN201
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{Path(path).as_posix()}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine, tables=[t.__table__ for t in (Cheque, FieldResult, CheckResultRow, DecisionRow,  # type: ignore[attr-defined]
                                                                           Review, User, AuditLog)])
    _ensure_columns(engine)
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
