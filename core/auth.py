"""JWT auth with individual user accounts. Role checks are enforced SERVER-side on every endpoint.

* Individual users (Phase 8) are created by a Bank Admin (API) or the bootstrap CLI (scripts/manage_users.py); each has a
  user ID, full name, optional email, role and status.
* Shared role accounts (username == role: uploader, reviewer, checker, bank_admin, auditor) are still seeded from the
  environment (CHEQUECHECK_PASSWORD_<ROLE>) for compatibility. They are marked kind="shared_role": actions taken
  through them are attributed to the ACCOUNT, not to an identifiable person, and the UI says so. Set
  CHEQUECHECK_SHARED_ACCOUNTS=off to stop seeding them (existing ones are then disabled).
* Identity comes ONLY from the signed token's subject (user ID). On every request the user is re-loaded from the
  database: a disabled user is rejected and the CURRENT role applies (a role claim inside the token is never trusted).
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

from core.db import Actor, User, audit, now

LOGGER = logging.getLogger(__name__)
ROLES = ("uploader", "reviewer", "checker", "bank_admin", "auditor")
PERMISSIONS: dict[str, set[str]] = {
    "upload": {"uploader", "bank_admin"},
    "read": set(ROLES),
    "review": {"reviewer", "bank_admin"},
    "check": {"checker", "bank_admin"},
    "audit": {"auditor", "bank_admin"},
    "admin": {"bank_admin"},
    # Phase 8
    "users_read": {"bank_admin", "auditor"},  # Users tab: profiles + everyone's activity (auditor read-only)
    "users_admin": {"bank_admin"},  # create users, change role / status, reset passwords
    "format_override": {"uploader", "reviewer", "bank_admin"},  # set the format when identification is uncertain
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
    """The authenticated user, as stored in the database at the time of the request."""

    user_id: str
    username: str
    role: str
    full_name: str | None = None
    kind: str = "individual"

    def actor(self) -> Actor:
        return Actor(self.user_id, self.username, self.full_name, self.role, self.kind)


def _principal(u: User) -> Principal:
    return Principal(user_id=u.id, username=u.name, role=u.role, full_name=u.full_name, kind=u.kind or "individual")


def shared_accounts_enabled() -> bool:
    return os.environ.get("CHEQUECHECK_SHARED_ACCOUNTS", "on").strip().lower() not in ("off", "0", "false", "no")


class AuthService:
    def __init__(self, engine, secret: str | None = None) -> None:  # noqa: ANN001
        self.engine = engine
        self.secret = secret or os.environ.get("CHEQUECHECK_JWT_SECRET") or ""
        if len(self.secret) < 32:
            LOGGER.warning("CHEQUECHECK_JWT_SECRET missing/short — using a random per-process secret (tokens reset on restart)")
            self.secret = secrets.token_hex(32)

    def seed_users(self) -> list[str]:
        """Shared role accounts from the environment (compatibility). Marked kind=shared_role: not a person."""
        created = []
        enabled = shared_accounts_enabled()
        with Session(self.engine) as s:
            for role in ROLES:
                u = s.exec(select(User).where(User.name == role)).first()
                if u is not None and (u.kind != "shared_role" or (u.status == "active") != enabled):
                    u.kind = "shared_role"
                    u.status = "active" if enabled else "disabled"
                    s.add(u)
                pw = os.environ.get(f"CHEQUECHECK_PASSWORD_{role.upper()}")
                if not pw or not enabled:
                    if enabled:
                        LOGGER.warning("no password configured for %s — shared account not available", role)
                    continue
                if u is None:
                    u = User(name=role, role=role, password_hash=hash_password(pw), kind="shared_role", status="active",
                             full_name=None, created_at=now())
                    s.add(u)
                    s.flush()
                    audit(s, Actor.system("system:startup"), "user.seeded_shared_account", f"user:{u.id}",
                          {"note": "shared role account from the environment; not an identifiable individual"},
                          after={"username": u.name, "role": u.role, "kind": u.kind, "status": u.status})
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
                if u is not None:  # a failed attempt on a real account is recorded (no password, no detail)
                    audit(s, Actor.system("system:auth"), "user.login_failed", f"user:{u.id}", {"username": u.name})
                    s.commit()
                return None
            if u.status != "active":
                audit(s, Actor.system("system:auth"), "user.login_refused", f"user:{u.id}", {"reason": f"account {u.status}"})
                s.commit()
                return None
            u.last_login_at = now()
            s.add(u)
            p = _principal(u)
            audit(s, p.actor(), "user.login", f"user:{u.id}", {})
            s.commit()
        return self.issue(p), p

    def issue(self, p: Principal, hours: float = TOKEN_HOURS, scope: str = "api") -> str:
        t = dt.datetime.now(dt.timezone.utc)
        return jwt.encode({"sub": p.user_id, "username": p.username, "role": p.role, "scope": scope,
                           "iat": t, "exp": t + dt.timedelta(hours=hours)}, self.secret, algorithm="HS256")

    def decode(self, token: str, scope: str = "api") -> Principal | None:
        """Verify the signature, then load the CURRENT user record: identity = token subject (user ID) only."""
        try:
            c = jwt.decode(token, self.secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            return None
        if c.get("scope") != scope or not c.get("sub"):
            return None
        with Session(self.engine) as s:
            u = s.get(User, c["sub"])
            if u is None or u.status != "active" or u.role not in ROLES:
                return None
            return _principal(u)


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
