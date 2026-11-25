"""Mock core bank API (separate process, port 8001). Fictional data only.

    uvicorn mock_bank.app:app --port 8001          (DB: env MOCK_BANK_DB, default data/mock_bank.db)
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel
from sqlmodel import Session, select

from core.logmask import install as install_log_masking

from .db import Account, ChequeBook, History, PositivePay, Presentation, Signature, StopPayment, get_engine

LOGGER = logging.getLogger("mock_bank")
MOCK_BANK_VERSION = "mock-bank-1.0.0"


class PresentationIn(BaseModel):
    account: str
    cheque_no: str
    ref: str | None = None


def create_app(db_path: str | None = None) -> FastAPI:
    engine = get_engine(db_path or os.environ.get("MOCK_BANK_DB", "data/mock_bank.db"))
    app = FastAPI(title="Mock Core Bank (fictional)", version=MOCK_BANK_VERSION)
    install_log_masking()

    def db() -> Session:  # type: ignore[misc]
        with Session(engine) as s:
            yield s

    def _account(s: Session, no: str) -> Account:
        a = s.get(Account, no)
        if a is None:
            raise HTTPException(404, "account not found")
        return a

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": MOCK_BANK_VERSION}

    @app.get("/accounts/{no}")
    def account(no: str, s: Session = Depends(db)) -> dict:
        a = _account(s, no)
        return {"number": a.number, "ifsc": a.ifsc, "bank_name": a.bank_name, "status": a.status,
                "holders": json.loads(a.holders), "required_signatories": a.required_signatories, "account_type": a.account_type}

    @app.get("/accounts/{no}/balance")
    def balance(no: str, s: Session = Depends(db)) -> dict:
        return {"number": no, "balance_paise": _account(s, no).balance_paise}

    @app.get("/accounts/{no}/cheques/{chq}/status")
    def cheque_status(no: str, chq: str, exclude_ref: str | None = None, s: Session = Depends(db)) -> dict:
        _account(s, no)
        books = s.exec(select(ChequeBook).where(ChequeBook.account == no)).all()
        issued = chq.isdigit() and any(int(b.from_no) <= int(chq) <= int(b.to_no) for b in books)
        stopped = s.exec(select(StopPayment).where(StopPayment.account == no, StopPayment.cheque_no == chq)).first() is not None
        pres = [p for p in s.exec(select(Presentation).where(Presentation.account == no, Presentation.cheque_no == chq)).all()
                if exclude_ref is None or p.ref != exclude_ref]
        return {"issued": issued, "stopped": stopped, "presented_before": bool(pres),
                "presented_at": pres[0].presented_at if pres else None}

    @app.get("/positive-pay/{no}/{chq}")
    def positive_pay(no: str, chq: str, s: Session = Depends(db)) -> dict:
        e = s.exec(select(PositivePay).where(PositivePay.account == no, PositivePay.cheque_no == chq)).first()
        if e is None:
            raise HTTPException(404, "no positive pay entry")
        return {"account": no, "cheque_no": chq, "date": e.date, "amount_paise": e.amount_paise, "payee": e.payee}

    @app.get("/accounts/{no}/signatures")
    def signatures(no: str, s: Session = Depends(db)) -> list[dict]:
        _account(s, no)
        return [{"id": x.id, "signatory_id": x.signatory_id, "name": x.name}
                for x in s.exec(select(Signature).where(Signature.account == no)).all()]

    @app.get("/signatures/{sig_id}/image")
    def signature_image(sig_id: int, s: Session = Depends(db)) -> Response:
        x = s.get(Signature, sig_id)
        if x is None or not Path(x.path).is_file():
            raise HTTPException(404, "signature image not found")
        return Response(Path(x.path).read_bytes(), media_type="image/png")

    @app.get("/accounts/{no}/history")
    def history(no: str, s: Session = Depends(db)) -> dict:
        _account(s, no)
        items = s.exec(select(History).where(History.account == no)).all()
        return {"items": [{"cheque_no": h.cheque_no, "date": h.date, "amount_paise": h.amount_paise, "payee": h.payee} for h in items]}

    @app.post("/presentations", status_code=201)
    def present(p: PresentationIn, s: Session = Depends(db)) -> dict:
        _account(s, p.account)
        if p.ref:
            dup = s.exec(select(Presentation).where(Presentation.account == p.account, Presentation.cheque_no == p.cheque_no,
                                                    Presentation.ref == p.ref)).first()
            if dup:
                return {"id": dup.id, "presented_at": dup.presented_at, "idempotent": True}
        row = Presentation(account=p.account, cheque_no=p.cheque_no, ref=p.ref)
        s.add(row)
        s.commit()
        s.refresh(row)
        return {"id": row.id, "presented_at": row.presented_at, "idempotent": False}

    return app


app = create_app()
