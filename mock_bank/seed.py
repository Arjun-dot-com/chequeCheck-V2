"""Seed the mock bank from data/synth/v1/bank_seed.json + hand-written demo accounts.

    python -m mock_bank.seed --seed-json data/synth/v1/bank_seed.json --db data/mock_bank.db [--reset]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from sqlmodel import Session, delete

from .db import Account, ChequeBook, History, PositivePay, Presentation, Signature, StopPayment, get_engine

DEMO_IFSC_PREFIX = "XDMO"  # fictional
# Demo account numbers avoid long runs of one digit: the account-number reader caps such reads at
# "uncertain" (known limitation: the printed recogniser miscounts repeats, e.g. 900000000003 -> 9000000003).
DEMO_ACCOUNTS: list[dict] = [
    {"number": "902718365401", "status": "active", "balance_paise": 50_00_000 * 100, "holders": ["Demo Active Holder"], "note": "healthy"},
    {"number": "902718365412", "status": "frozen", "balance_paise": 10_000 * 100, "holders": ["Demo Frozen Holder"], "note": "frozen"},
    {"number": "902718365423", "status": "active", "balance_paise": 5_00_000 * 100, "holders": ["Demo Stop Holder"], "stop": ["000123"]},
    {"number": "902718365434", "status": "active", "balance_paise": 100 * 100, "holders": ["Demo Low Funds"], "note": "low balance"},
]
FIRST = ["Ravi", "Anita", "Suresh", "Meera", "Imran", "Kavya", "Joseph", "Lakshmi", "Arjun", "Pooja"]
LAST = ["Traders", "Kumar", "Nair", "Enterprises", "Stores", "Reddy", "Agencies", "Iyer"]


def _rng_for(account: str) -> np.random.Generator:
    return np.random.default_rng(int(hashlib.sha256(account.encode()).hexdigest()[:12], 16))


def synthetic_history(account: str, start_no: int, n: int | None = None) -> list[History]:
    """Deterministic past transactions: log-normal amounts around an account-specific typical value."""
    rng = _rng_for(account)
    n = n if n is not None else int(rng.integers(4, 16))
    typical = math.exp(rng.uniform(math.log(500), math.log(2_00_000)))  # rupees
    out = []
    for k in range(n):
        rupees = max(1, int(typical * math.exp(rng.normal(0, 0.6))))
        day = 1 + int(rng.integers(0, 28))
        payee = f"{FIRST[int(rng.integers(len(FIRST)))]} {LAST[int(rng.integers(len(LAST)))]}"
        out.append(History(account=account, cheque_no=f"{max(1, start_no - n + k):06d}", date=f"2025-{1 + k % 12:02d}-{day:02d}",
                           amount_paise=rupees * 100, payee=payee))
    return out


def seed(seed_json: Path | None, db: Path, reset: bool = True) -> dict:
    engine = get_engine(db)
    counts = {"accounts": 0, "positive_pay": 0, "signatures": 0, "history": 0, "stop_payments": 0}
    with Session(engine) as s:
        if reset:
            for t in (Account, ChequeBook, StopPayment, PositivePay, Presentation, Signature, History):
                s.exec(delete(t))  # type: ignore[call-overload]
        if seed_json is not None and seed_json.is_file():
            doc = json.loads(seed_json.read_text(encoding="utf-8"))
            root = seed_json.parent.resolve()
            for a in doc["accounts"]:
                s.add(Account(number=a["account_number"], ifsc=a["ifsc"], bank_name=a["bank_name"], status=a["status"],
                              balance_paise=int(a["balance_paise"]), holders=json.dumps(a["holders"]),
                              required_signatories=len(a["signatories"]) if a["signing_rule"] == "jointly" else 1,
                              account_type=a["account_type"]))
                s.add(ChequeBook(account=a["account_number"], from_no=a["cheque_book_start"], to_no=a["cheque_book_end"]))
                for sig in a["signatories"]:
                    for rel in sig["ref_signatures"]:
                        s.add(Signature(account=a["account_number"], signatory_id=sig["signatory_id"], name=sig["name"],
                                        path=str(root / rel)))
                        counts["signatures"] += 1
                for pp in a.get("positive_pay", []):
                    s.add(PositivePay(account=a["account_number"], cheque_no=pp["cheque_number"], date=pp["date_iso"],
                                      amount_paise=int(pp["amount_paise"]), payee=pp["payee"]))
                    counts["positive_pay"] += 1
                hist = synthetic_history(a["account_number"], int(a["cheque_book_start"]))
                s.add_all(hist)
                counts["history"] += len(hist)
                counts["accounts"] += 1
        for d in DEMO_ACCOUNTS:
            s.add(Account(number=d["number"], ifsc=f"{DEMO_IFSC_PREFIX}0000001", bank_name="Demo Fictional Bank", status=d["status"],
                          balance_paise=d["balance_paise"], holders=json.dumps(d["holders"])))
            s.add(ChequeBook(account=d["number"], from_no="000100", to_no="000199"))
            for chq in d.get("stop", []):
                s.add(StopPayment(account=d["number"], cheque_no=chq))
                counts["stop_payments"] += 1
            hist = synthetic_history(d["number"], 100)
            s.add_all(hist)
            counts["history"] += len(hist)
            counts["accounts"] += 1
        s.commit()
    return counts


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed-json", default="data/synth/v1/bank_seed.json")
    ap.add_argument("--db", default="data/mock_bank.db")
    ap.add_argument("--no-reset", action="store_true")
    args = ap.parse_args(argv)
    print(json.dumps(seed(Path(args.seed_json), Path(args.db), reset=not args.no_reset)))


if __name__ == "__main__":
    main()
