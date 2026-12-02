"""Audit log hash chain: valid chain verifies; any edit/delete/reorder is detected."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from core.db import AuditLog, audit, get_engine, store_blob, verify_chain


def _attacker_drops_triggers(engine) -> None:  # noqa: ANN001
    """Simulates someone with raw database access: the triggers are gone, only the hash chain remains."""
    with engine.begin() as conn:
        conn.execute(text("DROP TRIGGER IF EXISTS auditlog_no_update"))
        conn.execute(text("DROP TRIGGER IF EXISTS auditlog_no_delete"))


def test_update_and_delete_refused_by_database(tmp_path: Path) -> None:
    engine = _fill(tmp_path)
    with Session(engine) as s:
        row = s.exec(select(AuditLog).where(AuditLog.id == 3)).one()
        row.payload = row.payload.replace("DECIDED", "APPROVED")
        s.add(row)
        with pytest.raises(IntegrityError, match="append-only"):
            s.commit()
    with Session(engine) as s:
        s.delete(s.exec(select(AuditLog).where(AuditLog.id == 2)).one())
        with pytest.raises(IntegrityError, match="append-only"):
            s.commit()
    with Session(engine) as s:
        assert verify_chain(s)[0]


def _fill(tmp_path: Path):  # noqa: ANN202
    engine = get_engine(tmp_path / "app.db")
    with Session(engine) as s:
        for i in range(5):
            audit(s, "system", "stage", f"cheque:{i}", {"stage": "DECIDED", "i": i})
        s.commit()
    return engine


def test_chain_verifies(tmp_path: Path) -> None:
    engine = _fill(tmp_path)
    with Session(engine) as s:
        ok, bad, msg = verify_chain(s)
        assert ok and bad is None and "5 rows" in msg
        rows = s.exec(select(AuditLog).order_by(AuditLog.id)).all()  # type: ignore[arg-type]
        assert rows[0].prev_hash == "0" * 64 and all(rows[i].prev_hash == rows[i - 1].hash for i in range(1, 5))


def test_payload_tamper_detected(tmp_path: Path) -> None:
    engine = _fill(tmp_path)
    _attacker_drops_triggers(engine)
    with Session(engine) as s:
        row = s.exec(select(AuditLog).where(AuditLog.id == 3)).one()
        row.payload = row.payload.replace("DECIDED", "APPROVED")
        s.add(row)
        s.commit()
        ok, bad, _ = verify_chain(s)
        assert not ok and bad == 3


def test_delete_and_rehash_detected(tmp_path: Path) -> None:
    engine = _fill(tmp_path)
    _attacker_drops_triggers(engine)
    with Session(engine) as s:
        s.delete(s.exec(select(AuditLog).where(AuditLog.id == 2)).one())
        s.commit()
        ok, bad, msg = verify_chain(s)
        assert not ok and bad == 3 and "prev_hash" in msg


def test_store_blob_content_addressed(tmp_path: Path) -> None:
    sha1, p1 = store_blob(b"abc", ".png", tmp_path / "store")
    sha2, p2 = store_blob(b"abc", ".png", tmp_path / "store")
    assert sha1 == sha2 and p1 == p2 and p1.name.startswith(sha1)
