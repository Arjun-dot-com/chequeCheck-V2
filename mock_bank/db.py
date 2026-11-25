"""Mock core-bank schema (its own SQLite DB, separate from the main app)."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

from sqlmodel import Field, Session, SQLModel, create_engine

DEFAULT_DB = os.environ.get("MOCK_BANK_DB", "data/mock_bank.db")


class Account(SQLModel, table=True):
    number: str = Field(primary_key=True)
    ifsc: str
    bank_name: str = ""
    status: str = "active"  # active | frozen | closed | dormant
    balance_paise: int = 0
    holders: str = "[]"  # JSON list
    required_signatories: int = 1
    account_type: str = "savings"


class ChequeBook(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account: str = Field(index=True)
    from_no: str
    to_no: str


class StopPayment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account: str = Field(index=True)
    cheque_no: str


class PositivePay(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account: str = Field(index=True)
    cheque_no: str
    date: str
    amount_paise: int
    payee: str


class Presentation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account: str = Field(index=True)
    cheque_no: str
    presented_at: str = Field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    ref: str | None = None  # presenter's reference (our cheque id) — re-sends with the same ref are idempotent


class Signature(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account: str = Field(index=True)
    signatory_id: str
    name: str = ""
    path: str


class History(SQLModel, table=True):
    """Past paid cheques of the account (synthetic) — used for behaviour checks (TM-02)."""

    id: int | None = Field(default=None, primary_key=True)
    account: str = Field(index=True)
    cheque_no: str
    date: str
    amount_paise: int
    payee: str


def get_engine(path: str | Path = DEFAULT_DB):  # noqa: ANN201
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{Path(path).as_posix()}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine, tables=[t.__table__ for t in (Account, ChequeBook, StopPayment, PositivePay,  # type: ignore[attr-defined]
                                                                           Presentation, Signature, History)])
    return engine


def session(engine) -> Session:  # noqa: ANN001
    return Session(engine)
