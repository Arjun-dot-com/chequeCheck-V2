"""Bootstrap / emergency user administration from the server console (Phase 8).

    venv\\Scripts\\python scripts\\manage_users.py create --username asha.example --full-name "Asha Example" --role bank_admin [--email ...]
    venv\\Scripts\\python scripts\\manage_users.py list
    venv\\Scripts\\python scripts\\manage_users.py disable --username asha.example --reason "left the bank"

Use it to create the FIRST named Bank Admin (who then manages everyone else in the Users tab), or when no admin can
sign in. The password is read from the prompt (or CHEQUECHECK_NEW_USER_PASSWORD for automation) and never echoed.
Every change is written to the audit log attributed to "system:cli" with the operating-system account that ran it -
the console is not an authenticated ChequeCheck identity, and the record says so.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sqlmodel import Session, select  # noqa: E402

from core.db import Actor, User, get_engine  # noqa: E402
from core.users import StatusChange, UserCreate, UserError, UserService, profile  # noqa: E402


def _cli_actor() -> Actor:
    return Actor(None, f"system:cli ({getpass.getuser()})", None, None, "system")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(REPO / "data" / "app.db"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--username", required=True)
    c.add_argument("--full-name", required=True)
    c.add_argument("--role", required=True)
    c.add_argument("--email")
    sub.add_parser("list")
    d = sub.add_parser("disable")
    d.add_argument("--username", required=True)
    d.add_argument("--reason", required=True)
    a = ap.parse_args()
    svc = UserService(get_engine(a.db))
    try:
        if a.cmd == "create":
            pw = os.environ.get("CHEQUECHECK_NEW_USER_PASSWORD") or getpass.getpass("password (min 10 chars): ")
            p = svc.create(_cli_actor(), UserCreate(username=a.username, full_name=a.full_name, role=a.role, email=a.email, password=pw))
            print(f"created {p['username']} ({p['full_name']}, {p['role']}) user_id={p['user_id']}")
        elif a.cmd == "list":
            for u in svc.list():
                print(f"{u['user_id']}  {u['username']:20} {u['full_name'] or '(shared role account)':28} {u['role']:11} {u['status']}")
        else:
            with Session(svc.engine) as s:
                u = s.exec(select(User).where(User.name == a.username)).first()
            if u is None:
                raise SystemExit("no such user")
            print(profile(u) | svc.set_status(_cli_actor(), u.id, StatusChange(status="disabled", reason=a.reason)))
    except UserError as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
