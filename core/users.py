"""User management, attributed activity and cheque lifecycle (Phase 8).

* Profiles: user ID (primary reference), username, full name, email, role, status, kind, created/updated/last login.
  Password hashes never leave this module.
* Every user-management change is an audit event attributed to the authenticated admin, with before/after values.
* Activity: audit events rendered with the actor's identity AS RECORDED AT THE TIME (name + role snapshots). Rows
  written before Phase 8 carry only an account name: they are shown as "not recorded", never back-filled.
* Lifecycle: the stages a cheque actually went through, each with the responsible person and time.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from core.auth import ROLES, hash_password, verify_password
from core.db import USER_STATUSES, Actor, AuditLog, Cheque, User, audit, now

RESERVED = set(ROLES) | {"system", "api", "admin", "root"}
USERNAME_RE = re.compile(r"^[a-z][a-z0-9._-]{2,39}$")


class UserError(ValueError):
    """A rejected user-management request (message safe to show)."""


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


class UserCreate(_Strict):
    username: str = Field(min_length=3, max_length=40)
    full_name: str = Field(min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=200)
    role: str
    password: str = Field(min_length=10, max_length=200)


class RoleChange(_Strict):
    role: str
    reason: str = Field(min_length=3, max_length=500)


class StatusChange(_Strict):
    status: str
    reason: str = Field(min_length=3, max_length=500)


class PasswordReset(_Strict):
    password: str = Field(min_length=10, max_length=200)
    reason: str = Field(min_length=3, max_length=500)


class OwnPasswordChange(_Strict):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


class ProfileUpdate(_Strict):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=200)
    reason: str = Field(min_length=3, max_length=500)


def profile(u: User) -> dict:
    return {"user_id": u.id, "username": u.name, "full_name": u.full_name, "email": u.email, "role": u.role,
            "status": u.status, "kind": u.kind or "individual", "created_at": u.created_at, "created_by_id": u.created_by_id,
            "updated_at": u.updated_at, "last_login_at": u.last_login_at}


def _public(u: User) -> dict:  # what an audit before/after may hold (never the password hash)
    return {"username": u.name, "full_name": u.full_name, "email": u.email, "role": u.role, "status": u.status, "kind": u.kind}


def _email(v: str | None) -> str | None:
    if v is None or not v.strip():
        return None
    v = v.strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise UserError("email is not valid")
    return v


class UserService:
    def __init__(self, engine) -> None:  # noqa: ANN001
        self.engine = engine

    # ------------------------------------------------------------------ read
    def list(self) -> list[dict]:
        with Session(self.engine) as s:
            users = s.exec(select(User)).all()
            counts: dict[str, int] = {}
            rows =s.exec(select(AuditLog.actor_id, AuditLog.at).where(col(AuditLog.actor_id).is_not(None))).all()
            last: dict[str, str] = {}
            for aid, at in rows:
                counts[aid] = counts.get(aid, 0) + 1
                last[aid] = max(last.get(aid, ""), at)
            out = [{**profile(u), "event_count": counts.get(u.id, 0), "last_activity_at": last.get(u.id)} for u in users]
            return sorted(out, key=lambda x: (x["kind"] != "individual", (x["full_name"] or x["username"]).lower()))

    def get(self, user_id: str) -> dict | None:
        with Session(self.engine) as s:
            u = s.get(User, user_id)
            return profile(u) if u else None

    # ------------------------------------------------------------------ admin actions (actor = authenticated admin)
    def create(self, actor: Actor, body: UserCreate) -> dict:
        username = body.username.strip().lower()
        if not USERNAME_RE.fullmatch(username) or username in RESERVED:
            raise UserError("username must be 3-40 characters (a-z, 0-9, . _ -), start with a letter, and not be a role name")
        if body.role not in ROLES:
            raise UserError("unknown role")
        with Session(self.engine) as s:
            if s.exec(select(User).where(User.name == username)).first() is not None:
                raise UserError("username already exists")
            u = User(name=username, role=body.role, password_hash=hash_password(body.password), full_name=body.full_name.strip(),
                     email=_email(body.email), status="active", kind="individual", created_at=now(), created_by_id=actor.user_id,
                     updated_at=now())
            s.add(u)
            s.flush()
            audit(s, actor, "user.created", f"user:{u.id}", {"note": "password set by administrator (not recorded)"}, after=_public(u))
            s.commit()
            return profile(u)

    def _change(self, actor: Actor, user_id: str, action: str, reason: str, apply) -> dict:  # noqa: ANN001
        with Session(self.engine) as s:
            u = s.get(User, user_id)
            if u is None:
                raise KeyError(user_id)
            before = _public(u)
            apply(u)
            u.updated_at = now()
            s.add(u)
            audit(s, actor, action, f"user:{u.id}", {"reason": reason}, before=before, after=_public(u))
            s.commit()
            return profile(u)

    def set_role(self, actor: Actor, user_id: str, body: RoleChange) -> dict:
        if body.role not in ROLES:
            raise UserError("unknown role")
        if user_id == actor.user_id:
            raise UserError("you cannot change your own role")

        def apply(u: User) -> None:
            if u.kind == "shared_role":
                raise UserError("a shared role account's role is fixed")
            u.role = body.role
        return self._change(actor, user_id, "user.role_changed", body.reason, apply)

    def set_status(self, actor: Actor, user_id: str, body: StatusChange) -> dict:
        if body.status not in USER_STATUSES:
            raise UserError("unknown status")
        if user_id == actor.user_id:
            raise UserError("you cannot change your own status")

        def apply(u: User) -> None:
            u.status = body.status
        return self._change(actor, user_id, "user.status_changed", body.reason, apply)

    def update_profile(self, actor: Actor, user_id: str, body: ProfileUpdate) -> dict:
        def apply(u: User) -> None:
            if body.full_name is not None:
                u.full_name = body.full_name.strip()
            if body.email is not None:
                u.email = _email(body.email)
        return self._change(actor, user_id, "user.profile_updated", body.reason, apply)

    def reset_password(self, actor: Actor, user_id: str, body: PasswordReset) -> dict:
        def apply(u: User) -> None:
            u.password_hash = hash_password(body.password)
        return self._change(actor, user_id, "user.password_reset", body.reason, apply)

    def change_own_password(self, actor: Actor, body: OwnPasswordChange) -> None:
        with Session(self.engine) as s:
            u = s.get(User, actor.user_id) if actor.user_id else None
            if u is None or not verify_password(body.current_password, u.password_hash):
                raise UserError("current password is not correct")
            if u.kind == "shared_role":
                raise UserError("shared role account passwords are set in the server environment")
            u.password_hash = hash_password(body.new_password)
            u.updated_at = now()
            s.add(u)
            audit(s, actor, "user.password_changed", f"user:{u.id}", {})
            s.commit()


# ---------------------------------------------------------------------- activity views
ACTION_LABEL = {
    "cheque.received": "Uploaded cheque", "cheque.format_selected": "Chose format at upload",
    "cheque.format_identified": "Format identified (automatic)", "cheque.format_override": "Changed cheque format",
    "cheque.decision": "System decision", "cheque.stage": "Processing stage", "cheque.final_outcome": "Final decision",
    "cheque.replay_requested": "Requested re-run & compare", "cheque.base_run_set": "Re-processed after format change",
    "review.start": "Started review", "field.corrected": "Corrected field", "review.remark": "Added review remark",
    "review.propose": "Reviewed (proposed outcome)", "review.proposal_blocked": "Proposal blocked by rules",
    "review.check_approve": "Checker verification: approved", "review.check_reject": "Checker verification: returned",
    "report.exported": "Exported report", "user.created": "Created user", "user.role_changed": "Changed user role",
    "user.status_changed": "Changed user status", "user.password_reset": "Reset user password",
    "user.password_changed": "Changed own password", "user.profile_updated": "Updated user profile",
    "user.login": "Signed in", "user.login_failed": "Failed sign-in", "user.login_refused": "Sign-in refused",
    "user.seeded_shared_account": "Shared role account created",
}


def actor_view(r: AuditLog) -> dict:
    if r.hash_v != 2:  # written before Phase 8: only an account name was stored
        system = r.actor in ("system", "api")
        return {"user_id": None, "username": r.actor, "name": None, "role": None,
                "attribution": "system" if system else "not_recorded",
                "note": None if system else "recorded before individual attribution: account name only; person and role not recorded"}
    kind = r.actor_kind or "individual"
    note = {"shared_role": "shared role account - not an identifiable individual",
            "unattributed": "account name only; no user ID was recorded"}.get(kind)
    return {"user_id": r.actor_id, "username": r.actor, "name": r.actor_name, "role": r.actor_role,
            "attribution": kind if kind in ("individual", "shared_role", "system") else "not_recorded", "note": note}


def event_view(r: AuditLog, include_payload: bool = True) -> dict:
    out = {"id": r.id, "event_id": r.event_id, "at": r.at, "action": r.action, "action_label": ACTION_LABEL.get(r.action, r.action),
           "entity": r.entity, "entity_type": r.entity_type or r.entity.partition(":")[0], "entity_id": r.entity_id or r.entity.partition(":")[2],
           "cheque_id": r.entity.partition(":")[2] if r.entity.startswith("cheque:") else None,
           "actor": actor_view(r), "before": json.loads(r.before) if r.before else None, "after": json.loads(r.after) if r.after else None}
    if include_payload:
        out["details"] = json.loads(r.payload) if r.payload else {}
    return out


def query_events(engine, *, actor_id: str | None = None, entity: str | None = None, action: str | None = None,  # noqa: ANN001
                 limit: int = 500, before_id: int | None = None, include_system: bool = True) -> list[dict]:
    with Session(engine) as s:
        q = select(AuditLog)
        if actor_id:
            q = q.where(AuditLog.actor_id == actor_id)
        if entity:
            q = q.where(AuditLog.entity == entity)
        if action:
            q = q.where(AuditLog.action == action)
        if before_id:
            q = q.where(col(AuditLog.id) < before_id)
        if not include_system:
            q = q.where(AuditLog.actor_kind != "system")
        rows = s.exec(q.order_by(col(AuditLog.id).desc()).limit(min(max(limit, 1), 2000))).all()
        return [event_view(r) for r in rows]


# ---------------------------------------------------------------------- cheque lifecycle
_PROCESSING = {"QUALITY_OK", "PREPROCESSED", "DETECTED", "EXTRACTED", "VALIDATED"}


def lifecycle(engine, cheque_id: str) -> dict | None:
    """Stages that actually occurred, in order, each with who and when. System stages are attributed to 'system'."""
    with Session(engine) as s:
        c = s.get(Cheque, cheque_id)
        if c is None:
            return None
        rows = s.exec(select(AuditLog).where(AuditLog.entity == f"cheque:{cheque_id}").order_by(col(AuditLog.id))).all()
    stages: list[dict] = []
    seen_processing: set[int] = set()

    def add(stage: str, r: AuditLog, **extra: object) -> None:
        stages.append({"stage": stage, "at": r.at, "action": r.action, "event_id": r.event_id, "audit_row": r.id,
                       "actor": actor_view(r), **extra})

    for r in rows:
        p = json.loads(r.payload) if r.payload else {}
        run = int(p.get("run", 0) or 0)
        if r.action == "cheque.received":
            add("Uploaded", r, mode=p.get("mode"), format_requested=p.get("format_requested"))
        elif r.action == "cheque.format_selected":
            add("Format chosen at upload", r, format=p.get("format"))
        elif r.action == "cheque.format_override":
            add("Format changed", r, before=json.loads(r.before) if r.before else None, after=json.loads(r.after) if r.after else None,
                reason=p.get("reason"))
        elif r.action == "cheque.stage" and p.get("stage") in _PROCESSING and run not in seen_processing:
            seen_processing.add(run)
            add("Processing" if run == 0 else f"Processing (run {run})", r)
        elif r.action == "cheque.decision":
            label = "System decision" if run == 0 else f"System decision (run {run})"
            add(label, r, outcome=p.get("outcome"), deciding_rule=p.get("deciding_rule"), run=run)
        elif r.action == "review.start":
            add("Review started", r)
        elif r.action == "field.corrected":
            add("Field corrected", r, field=p.get("field"), reason=p.get("reason"),
                before=json.loads(r.before) if r.before else None, after=json.loads(r.after) if r.after else None)
        elif r.action == "review.remark":
            add("Remark added", r, text=p.get("text"))
        elif r.action == "review.propose":
            add("Reviewed", r, proposed_outcome=p.get("proposed_outcome"), reason=p.get("reason"))
        elif r.action in ("review.check_approve", "review.check_reject"):
            add("Checked" if r.action.endswith("approve") else "Returned by checker", r, reason=p.get("reason"))
        elif r.action == "cheque.final_outcome":
            add("Final decision", r, outcome=p.get("outcome"))
        elif r.action == "report.exported":
            add("Report exported", r)
        elif r.action == "cheque.replay_requested":
            add("Re-run requested", r)
    return {"cheque_id": cheque_id, "current_stage": c.stage, "final_outcome": c.final_outcome, "stages": stages,
            "uploaded_by": json.loads(c.uploader_snapshot) if c.uploader_snapshot else None,
            "note": None if c.uploader_snapshot else "uploaded before individual attribution: uploader shown by account name only"}
