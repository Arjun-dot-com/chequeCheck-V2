"""Simple JWT auth with seeded role users. Role checks are enforced SERVER-side on every endpoint.

Users (username == role): uploader, reviewer, checker, bank_admin, auditor. Passwords come from the
environment / .env (CHEQUECHECK_PASSWORD_<ROLE>); a user without a configured password is not created.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import logging
import os
import secrets
from pathlib import Path

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlmodel import Session, select

from core.db import User

LOGGER = logging.getLogger(__name__)
ROLES = ("uploader", "reviewer", "checker", "bank_admin", "auditor")
PERMISSIONS: dict[str, set[str]] = {
    "upload": {"uploader", "bank_admin"},
    "read": set(ROLES),
    "review": {"reviewer", "bank_admin"},
    "check": {"checker", "bank_admin"},
    "audit": {"auditor", "bank_admin"},
    "admin": {"bank_admin"},
}
TOKEN_HOURS = 8
_bearer = HTTPBearer(auto_error=False)


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines); existing environment variables win."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"pbkdf2_sha256$200000${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, digest = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except ValueError:
        return False


class Principal(BaseModel):
    user_id: str
    username: str
    role: str


class AuthService:
    def __init__(self, engine, secret: str | None = None) -> None:  # noqa: ANN001
        self.engine = engine
        self.secret = secret or os.environ.get("CHEQUECHECK_JWT_SECRET") or ""
        if len(self.secret) < 32:
            LOGGER.warning("CHEQUECHECK_JWT_SECRET missing/short — using a random per-process secret (tokens reset on restart)")
            self.secret = secrets.token_hex(32)

    def seed_users(self) -> list[str]:
        created = []
        with Session(self.engine) as s:
            for role in ROLES:
                pw = os.environ.get(f"CHEQUECHECK_PASSWORD_{role.upper()}")
                if not pw:
                    LOGGER.warning("no password configured for %s — user not available", role)
                    continue
                u = s.exec(select(User).where(User.name == role)).first()
                if u is None:
                    s.add(User(name=role, role=role, password_hash=hash_password(pw)))
                    created.append(role)
                elif not verify_password(pw, u.password_hash):
                    u.password_hash = hash_password(pw)  # password rotated in .env
                    s.add(u)
            s.commit()
        return created

    def login(self, username: str, password: str) -> tuple[str, Principal] | None:
        with Session(self.engine) as s:
            u = s.exec(select(User).where(User.name == username)).first()
            if u is None or not u.password_hash or not verify_password(password, u.password_hash):
                return None
            p = Principal(user_id=u.id, username=u.name, role=u.role)
        return self.issue(p), p

    def issue(self, p: Principal, hours: float = TOKEN_HOURS, scope: str = "api") -> str:
        now = dt.datetime.now(dt.timezone.utc)
        return jwt.encode({"sub": p.user_id, "username": p.username, "role": p.role, "scope": scope,
                           "iat": now, "exp": now + dt.timedelta(hours=hours)}, self.secret, algorithm="HS256")

    def decode(self, token: str, scope: str = "api") -> Principal | None:
        try:
            c = jwt.decode(token, self.secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            return None
        if c.get("scope") != scope or c.get("role") not in ROLES:
            return None
        return Principal(user_id=c["sub"], username=c["username"], role=c["role"])


def require(perm: str):  # noqa: ANN201
    """FastAPI dependency: authenticated principal with a role allowed for ``perm`` (401 / 403 otherwise)."""

    def dep(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
        auth: AuthService = request.app.state.auth
        p = auth.decode(cred.credentials) if cred else None
        if p is None:
            raise HTTPException(401, "not authenticated")
        if p.role not in PERMISSIONS[perm]:
            raise HTTPException(403, "not permitted")
        return p

    return dep
