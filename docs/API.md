# ChequeCheck V2 — API reference

Base URL: the FastAPI app (`api/main.py`, default port 8000). JSON in and out unless stated.
Every endpoint except `POST /auth/login` and `GET /healthz` needs `Authorization: Bearer <token>`.

## Identity and permissions

* **Identity comes only from the token.** On every request the token's signature is verified and the user is re-loaded
  from the database by user ID (the token subject).
  * A disabled user is rejected (401).
  * The user's **current** role applies; a role claim inside the token is ignored.
  * Request bodies are strict: unknown fields such as `user_id`, `username` or `actor` are rejected (422). Extra
    multipart form fields are ignored.
  * No endpoint lets a caller attribute an action to someone else.
* **Errors:** 401 means not authenticated, disabled, or the token is invalid. 403 means the role lacks the permission.
  Clients only ever receive generic error messages.

| Permission | Roles |
|---|---|
| `read` | all five roles |
| `upload` | uploader, bank_admin |
| `review` | reviewer (UI label "Receiver"), bank_admin |
| `check` | checker, bank_admin |
| `audit` | auditor, bank_admin |
| `admin` | bank_admin |
| `users_read` | bank_admin, auditor (read-only) |
| `users_admin` | bank_admin |
| `format_override` | uploader, reviewer, bank_admin |
| `review\|check` | reviewer, checker, bank_admin (remarks) |

The checker of a proposal must be a different user (by user ID) from the reviewer who made it.

## Auth and own profile

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/auth/login` | public | `{username, password}` → `{token, role, username, user_id, full_name, kind}`. Disabled accounts are refused. Logins, failed attempts and refusals are audited. |
| POST | `/auth/events-token` | read | short-lived token for the SSE stream |
| GET | `/me` | read | own profile + `permissions` |
| GET | `/me/activity?limit=` | read | own audit events (read-only) |
| POST | `/me/password` | read | `{current_password, new_password}`; individual accounts only; audited |

## Users (Users tab)

**Profile:** `{user_id, username, full_name, email, role, status: active|disabled, kind: individual|shared_role,
created_at, created_by_id, updated_at, last_login_at}`.
`GET /users` adds `event_count` and `last_activity_at`. Password hashes are never returned.

| Method | Path | Permission | Body / notes |
|---|---|---|---|
| GET | `/users` | users_read | all profiles, individuals first |
| GET | `/users/{user_id}` | users_read | one profile |
| GET | `/users/{user_id}/activity?limit=` | users_read | `{user, events[]}`: events recorded with that user ID |
| POST | `/users` | users_admin | `{username, full_name, email?, role, password}` → 201 profile. The username must be 3–40 characters `a-z0-9._-` and not a role name. |
| POST | `/users/{id}/role` | users_admin | `{role, reason}`; not your own; shared accounts' roles are fixed |
| POST | `/users/{id}/status` | users_admin | `{status, reason}`; not your own. Disabling ends the user's sessions immediately. |
| POST | `/users/{id}/profile` | users_admin | `{full_name?, email?, reason}` |
| POST | `/users/{id}/password` | users_admin | `{password, reason}`; the password is never logged |

Every change writes an audit event attributed to the admin, with **before** and **after** profile values (never the password).

## Activity / audit

**Event:**
```json
{"id": 42, "event_id": "…", "at": "2026-12-02T10:00:00.000+00:00", "action": "field.corrected",
 "action_label": "Corrected field", "entity": "cheque:<id>", "entity_type": "cheque", "entity_id": "<id>",
 "cheque_id": "<id>",
 "actor": {"user_id": "…", "username": "bala.iyer", "name": "Bala Iyer", "role": "reviewer",
           "attribution": "individual", "note": null},
 "before": {"value": "ANITA TRADRS", "state": "uncertain", "confidence": 0.4},
 "after": {"value": "ANITA TRADERS", "state": "confident", "confidence": null},
 "details": {"field": "payee", "reason": "read from image", "run": 1}}
```

`actor.name` and `actor.role` are **snapshots taken at the time of the event**. Later profile changes do not alter them.
`actor.attribution` takes one of these values:

| Value | Meaning |
|---|---|
| `individual` | a named person |
| `shared_role` | a seeded role account, not an identifiable person |
| `system` | an automatic step |
| `not_recorded` | the event was written before individual attribution existed: only an account name was stored, never back-filled |

| Method | Path | Permission | Notes |
|---|---|---|---|
| GET | `/activity?actor_id=&cheque_id=&action=&limit=&before_id=` | users_read | attributed events, newest first (max 2000) |
| GET | `/cheques/{id}/activity` | read | lifecycle: `{stages[{stage, at, actor, …}], uploaded_by, current_stage, final_outcome, note}`. Lists only the stages that occurred. |
| GET | `/cheques/{id}/audit` | audit | raw chain rows + `actor_detail`, `before`, `after`, chain verification |
| GET | `/audit?limit=` | audit | newest rows + `actor_detail` (legacy) |

Lifecycle stages:
* Uploaded
* Format chosen at upload / Format changed
* Processing (per run)
* System decision (per run)
* Review started
* Field corrected (one per field, with before and after)
* Remark added
* Reviewed
* Checked / Returned by checker
* Final decision
* Report exported, Re-run requested

**Audit actions recorded:**

* Cheques:
  * `cheque.received` (the upload)
  * `cheque.format_selected`, `cheque.format_identified`, `cheque.format_override`, `cheque.base_run_set`
  * `cheque.stage`, `cheque.decision`
  * `cheque.replay_requested`, `cheque.replay`
  * `cheque.final_outcome`
* Review:
  * `review.start`, `field.corrected`, `review.remark`
  * `review.propose`, `review.proposal_blocked`
  * `review.check_approve`, `review.check_reject`
* Reports and bank: `report.exported`, `bank.presentation_recorded`
* Users:
  * `user.created`, `user.role_changed`, `user.status_changed`, `user.profile_updated`
  * `user.password_reset`, `user.password_changed`
  * `user.login`, `user.login_failed`, `user.login_refused`
  * `user.seeded_shared_account`

There are no endpoints that update or delete audit history. The database refuses UPDATE and DELETE on the audit table
(triggers). Each row is hash-chained, and version 2 hashes cover the actor ID, name/role snapshots, entity and before/after.

## Cheques

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/cheques` | upload | multipart `file`, `mode` (presenting\|paying), `format` (auto\|cts2010_synthetic\|idrbt) → 202 `{id, events_token}`. The uploader is the token's user. |
| GET | `/cheques?limit=` | read | list items + `format`, `uploaded_by` |
| GET | `/cheques/{id}?run=` | read | full result: fields (value, raw, state, confidence, box), checks, decision, risk, `format`, `uploaded_by`, `review.{base_run, awaiting_review, …}`, `explanation` |
| GET | `/cheques/{id}/image` | read | stored image |
| GET | `/cheques/{id}/canonical?run=` | read | common field representation |
| GET | `/cheques/{id}/events?token=` | events token | SSE stage updates |
| GET | `/cheques/{id}/report.pdf` | read | PDF; **audited** as `report.exported` |
| POST | `/cheques/{id}/replay` | admin | re-run & compare; audited as `cheque.replay_requested` |
| POST | `/cheques/{id}/format` | format_override | `{format, reason}` → `{run, decision, deciding_rule}`; details below |
| GET | `/review-queue` | review | cheques awaiting review: `base_run`, `uploaded_by`, `review_started_by_id` |
| POST | `/cheques/{id}/review/start` | review | records who started the review (not an exclusive lock) |
| POST | `/cheques/{id}/remarks` | review\|check | `{text}` → 201 |
| POST | `/cheques/{id}/review` | review | `{corrections[{field, value, reason}], proposed_outcome, reason}`; each correction is audited as a separate `field.corrected` event |
| GET | `/checker-queue` | check | proposals awaiting a checker, with `proposed_by_id` |
| POST | `/cheques/{id}/check` | check | `{action: approve\|reject, reason}`; must be a different user from the proposer |
| GET | `/cheques/{id}/review-history` | read | review rows (`by`, `by_id`) |
| GET | `/health` | read | component readiness + chain status; `GET /healthz` is public |

**Manual format override** (`POST /cheques/{id}/format`):
* Allowed only before a review proposal exists.
* The automatic result is kept as evidence.
* The cheque is re-processed as a new run, and reviewers work from that run (`review.base_run`). The original run is never changed.
* **An override never releases a cheque from human review by itself.** If the cheque needed review before, `awaiting_review` stays true.

## Compatibility

* All pre-Phase-8 endpoints and response fields are unchanged. New fields are additive.
* `review.submit` / `check` now take the actor from the session. Their bodies were already identity-free; unknown keys are now rejected.
* Database migration is automatic on start (`core/db.py` `_ensure_columns`, forward-only): new nullable columns on
  `user`, `cheque` and `auditlog`, plus the append-only triggers. Existing rows are not rewritten, and old audit rows keep verifying.
