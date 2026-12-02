# Phase 8 — Multi-format processing in the app, user management and action attribution

Date: 2026-12-02. API reference: [API.md](API.md). The backend and frontend were extended, not rewritten.

## 1. What changed for users

| Area | Before | Now |
|---|---|---|
| Accounts | one shared account per role (`uploader`, `reviewer`, …) | **individual accounts** (full name, user ID, email, role, status); shared accounts kept for compatibility and clearly marked "not an individual" |
| Who did it | audit `actor` = account name (e.g. "reviewer") | every event stores the **user ID**, plus a snapshot of the person's **name and role at that moment**, the entity, and before/after values |
| Users tab | — | Bank Admin and Auditor: everyone's profile and a **"who did what"** activity view; per-person history; admin actions (add user, change role, disable, reset password) |
| Cheque page | uploader not shown | "Submitted … **by <name>**", a **Cheque lifecycle** card (only the stages that occurred, each with person, role and time), start review, review remarks, **manual format selection** when identification is uncertain |
| Audit log | account names | person + role at the time; before/after on the event drawer |
| Settings | username only | own profile (full name, user ID, email, status, last sign-in), change password, own recent activity |

Screenshots of these screens were taken from a preview run with fictional people (Edge, headless): the Users tab
(people and activity), a user's activity drawer, the cheque lifecycle, the receiver's cheque view with the
format-selection button, and the audit log. They are not committed, because the preview database is throwaway.

## 2. Roles and permissions (preserved)

The five roles are unchanged: `uploader`, `reviewer` (UI label **Receiver**), `checker`, `bank_admin`, `auditor`. So are
the existing permissions (upload, read, review, check, audit, admin). New permissions:
* `users_read` — Bank Admin, Auditor (read-only).
* `users_admin` — Bank Admin.
* `format_override` — Uploader, Receiver, Bank Admin.
* Remarks — Receiver, Checker, Bank Admin.

Every check is server-side. The frontend only hides what a role cannot use.

## 3. Identity rules and how they are enforced

| Rule | Enforcement |
|---|---|
| Identity from the authenticated session | Signed JWT. On every request the user is re-loaded **by user ID** from the database (`core/auth.py`). |
| Never trust a frontend-supplied name | No endpoint accepts an actor. Bodies are strict (`extra="forbid"`): `user_id` / `username` / `actor` give 422. Extra form fields on upload are ignored. |
| User ID is the primary actor reference | `auditlog.actor_id`, `cheque.uploaded_by_id`, `final_by_id`, `review_started_by_id`, `proposed_by` |
| Name and role preserved as at the time | `actor_name` / `actor_role` snapshots per event; a test renames a user and changes their role, and history still shows the old values |
| Uploader never overwritten | `uploaded_by_id` + `uploader_snapshot` are written once at upload; receiver and checker are separate events |
| Corrections as separate events, original + corrected | one `field.corrected` event per field, `before {value, state, confidence, raw_text}` → `after` |
| Users cannot edit or delete history | No such endpoint exists. SQLite **triggers refuse UPDATE/DELETE** on `auditlog`, and the hash chain (v2 covers the identity fields) detects raw-file tampering. |
| No attributing an action to another person | Same as above. Also: the checker ≠ reviewer check uses user IDs; a role claim inside a token is ignored; a disabled user's token stops working at once. |
| Do not fabricate history | Rows written before this phase are shown as **"Not recorded (account name only)"**, never back-filled. Cheques uploaded earlier say so on the lifecycle card. |

## 4. Audit trail

Each event records:
* event ID and timestamp;
* actor user ID, name snapshot, role snapshot and kind (individual / shared_role / system);
* action, entity type and entity ID;
* before/after (JSON);
* structured metadata (`payload`).

The log covers cheque processing, review, checking, report export, format selection/override, user management, sign-ins,
failed sign-ins and refused sign-ins. Auditors read it; nobody can modify it.

The full list of recorded actions is in [API.md](API.md#activity--audit).

Not exposed:
* password hashes and passwords;
* the names of non-existent usernames tried at sign-in, which are not recorded at all.

## 5. Multi-format upload and the format override
* The upload panel already offered automatic / CTS-2010 / IDRBT (Phase 3).
* The cheque page shows the detected format, its similarity and margin, and whether it was automatic or manual.
* It also shows field values, boxes, confidence and state, validation results, and review/rejection reasons (Phases 3–7).
* **When identification is uncertain** the format card says so and offers **"Select format manually"**:
  * The server records the person, the reason, and before/after.
  * It keeps the automatic prediction as evidence.
  * It re-processes the cheque as a new run, and reviewers work from that run. Run 0 is never changed.
* **A manual override never releases a cheque from review by itself.** In the preview run, an override made the system
  approve the re-processed run, which removed the cheque from the review queue without anyone reviewing it. That is now
  blocked: the server-computed `awaiting_review` stays true, and a person must still propose (and, where required, a
  checker approve) the outcome. A test covers this.

## 6. Lifecycle mapping

The brief's lifecycle (Uploaded → Received → Processing → Reviewed → Checked → Final decision) maps onto the existing
workflow as follows. In this application, "Received" is the system intake that happens on upload.

| Stage | What triggers it | Attributed to |
|---|---|---|
| Uploaded | `cheque.received` | the uploader |
| Format chosen / changed | `cheque.format_selected` / `cheque.format_override` | the person |
| Processing | system stage events | System |
| System decision | `cheque.decision` | System |
| Review started | `review.start` | the receiver |
| Field corrected, Remark added | per event | the receiver / checker |
| Reviewed | `review.propose` | the receiver |
| Checked / Returned by checker | `review.check_*` | the checker |
| Final decision | `cheque.final_outcome` | whoever finalised it |
| Report exported | `report.exported` | the person |

Actions from the brief's examples that the application does not have are **not invented**:
* There is no cheque *assignment* workflow; "Start review" records who took the cheque.
* There is no in-app bank-configuration editor; configuration lives in files on the server.

## 7. Bootstrapping real people
1. `venv\Scripts\python scripts\manage_users.py create --username <name> --full-name "<Full Name>" --role bank_admin`.
   This creates the first named Bank Admin. The CLI action is recorded as `system:cli (<OS account>)`.
2. That admin adds everyone else in **Users → Add user**.
3. Set `CHEQUECHECK_SHARED_ACCOUNTS=off`. The shared role accounts are then disabled at the next start. Their past actions
   stay in the history, labelled as shared accounts.

## 8. Tests
* `tests/test_phase8_identity.py` (10 tests):
  * A full upload → start review → remark → correction → proposal → checker → final flow with four named people. Each
    lifecycle stage shows the right person and role; the uploader is preserved.
  * Spoofing: form fields and JSON fields naming another person are ignored or rejected. A token signed with the wrong
    secret is rejected (401), as is a token edited without re-signing. A correctly signed token with an elevated role
    claim still gets the database role (403).
  * Role and status changes apply immediately to existing tokens.
  * User-management permissions: uploader 403, auditor read-only, no self role change, reserved names, strict bodies,
    no password hash in responses.
  * The maker cannot be their own checker.
  * The DB refuses UPDATE on audit rows. Legacy rows show as "not recorded" and still verify. No PUT/PATCH/DELETE routes exist.
  * The format override is recorded with before/after, re-processes the cheque, and FM-01 passes.
  * The override does not release a cheque from review.
  * Report export and sign-in are attributed.
* `tests/test_audit_chain.py`: updated to prove both layers — the database refuses edits, and when an attacker drops the
  triggers the hash chain still detects the change.
* Full suite: 427 passed. The frontend type-checks and builds.

## 9. Known limitations
* Shared role accounts stay enabled by default for compatibility. Until they are turned off, actions taken through them
  are attributable only to the account, and the UI labels them so.
* Someone with direct write access to the database file can drop the triggers. The hash chain then shows that rows were
  altered, but cannot say what they said before. Keep `data/app.db` off-limits and back it up.
* There is no MFA, password-complexity policy beyond 10 characters, or lockout after failed sign-ins (failures are recorded).
* Every role can read any cheque and its lifecycle, as before. Per-cheque access restriction was out of scope.
* "Start review" is informational, not an exclusive lock.

## 10. Verification
* Backend: full suite **427 passed** (2026-12-03).
* Frontend: `npx tsc --noEmit` and `npm run build` pass. The preview run had no browser console errors.
