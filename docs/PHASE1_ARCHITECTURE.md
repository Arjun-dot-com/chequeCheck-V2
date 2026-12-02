# Phase 1 — Repository inspection and architecture assessment

Scope: inspection only. No pipeline, model, API or UI behaviour was changed in this phase.
Facts below were read from the code at commit `876aaa2` (branch `ui-refresh`).

---

## 1. Architecture overview

```
Browser (React SPA) ──HTTP/JSON + SSE──▶ FastAPI API (api/main.py, port 8000)
   Vercel in production                      │  JWT auth + role checks (core/auth.py)
   (frontend/vercel.json rewrites            │
    API paths to a Hugging Face Space)       ├─▶ Orchestrator (core/orchestrator.py) ── single GPU worker thread
                                             │      stage machine RECEIVED → QUALITY_OK → PREPROCESSED → DETECTED
                                             │      → EXTRACTED → VALIDATED → DECIDED (→ IN_REVIEW / REVIEWED / CHECKED)
                                             │      ├─ cv_core/ extraction (detector + readers)
                                             │      ├─ validation/ rules engine + decision engine
                                             │      └─ core/bank_client.py ──HTTP──▶ Mock core bank (mock_bank/app.py, port 8001)
                                             ├─▶ ReviewService (core/review.py): maker-checker
                                             ├─▶ PDF report (core/report.py, ReportLab)
                                             └─▶ SQLite data/app.db (SQLModel) + content-addressed image store data/store/
```

- One process serves the API and the built frontend (`frontend/dist`). Locally it is started by
  `scripts/start_all.ps1`, which also starts the mock bank.
- In production the frontend is on Vercel and the API on a Hugging Face Space. **Every new API path must also be
  added to `frontend/vercel.json`**, or the deployed UI cannot reach it.

## 2. Technology stack

| Layer | Technology (installed version) |
|---|---|
| API | FastAPI + uvicorn, Pydantic v2, SQLModel |
| Auth | PyJWT (HS256), PBKDF2-SHA256 password hashes |
| CV / ML | PyTorch 2.14 (CUDA 13), transformers 4.57.6 (TrOCR), ultralytics 8.4 (YOLOv8s), OpenCV, Pillow |
| Text utilities | rapidfuzz (edit distances), PyYAML |
| Reports | ReportLab (PDF) |
| Frontend | React 19, TypeScript 5.6, Vite 7, Tailwind CSS 4, motion, lucide-react; hash routing; no state library |
| Storage | SQLite (`data/app.db`, `data/mock_bank.db`), files under `data/store/` |
| Not installed | openpyxl, PaddleOCR (deliberately not added) |

## 3. Database and authentication

**Main database (`core/db.py`):**

| Table | Purpose | Identity fields |
|---|---|---|
| `Cheque` | one row per upload; stage, stage history, quality, detections, review state | `uploaded_by` (**username string**), `proposed_by` (user id), `final_by` (username) |
| `FieldResult` | field reads per *run* (0 = original, n = reviewer correction or replay); full provenance JSON | – |
| `CheckResultRow`, `DecisionRow` | rule outcomes and decisions per run, with model and rule versions | – |
| `Review` | maker-checker actions (`propose`, `check_approve`, `check_reject`) | `user_id`, `username` |
| `User` | `id`, `name` (= username), `role`, `password_hash` | **no full name, e-mail, active flag or timestamps** |
| `AuditLog` | append-only, SHA-256 hash-chained events | `actor` (**username string only**) |

**Authentication (`core/auth.py`):**
- JWT valid for 8 hours. Server-sent events use a separate 15-minute token (`scope=events`).
- Users are **seeded from environment variables**: exactly **one account per role**, with username equal to the role
  (`uploader`, `reviewer`, `checker`, `bank_admin`, `auditor`). Passwords come from `CHEQUECHECK_PASSWORD_<ROLE>`.
- There is no registration and no user-management endpoint.
- Permissions are enforced server-side on every endpoint through `require(perm)`.

## 4. Cheque-processing pipeline

1. **Upload:** `POST /cheques` (≤10 MB, PNG/JPEG/PDF page 1, rate-limited) stores a content-addressed image and
   enqueues the cheque.
2. **Quality check (IQ-01):** blur, glare, resolution, skew. A failure gives RECAPTURE.
3. **Preprocessing:** deskew. One prepared image is used for both detection and cropping; boxes are mapped back
   to original coordinates.
4. **Detection:** YOLOv8s with 9 classes. Missing classes get **CTS-2010 template-fallback** crops, which are never
   allowed to be `confident`.
5. **Readers** (`cv_core/readers/`, version 1.3 after the OCR sprint):
   - TrOCR-handwritten for payee, words, figures and the date line, plus secondary paths: constrained decoding,
     digits-only figures, pen-ink isolation;
   - date-box digit CNN;
   - TrOCR-printed for IFSC, account number and bank block;
   - template-matching MICR reader (optical only).
6. **Cross-field logic:** words↔figures agreement (selection only), and calibrated corroboration of figures by
   confident words.
7. **Rules engine (`validation/`):** 20 rules. Each has outcomes pass / fail_verified / fail_unverified /
   not_checked / not_applicable, plus required/optional and a hard flag.
   - IQ-01 image quality.
   - EX-01…07 extraction consistency (EX-01 words = figures; EX-06 MICR bank code vs IFSC uses a `bank_codes` map).
   - RL-01…04 instrument rules (stale, post-dated, alteration, crossing).
   - AC-01…06 account checks against the mock bank, paying mode only.
   - SG-01 signature similarity.
   - TM-02 behaviour against account history.
8. **Decision engine:** precedence RECAPTURE → REJECTED (hard verified fail) → ON_HOLD (verified post-dated) →
   NEEDS_REVIEW → risk → APPROVED. The risk band is uncalibrated.
9. **Human review:** the receiver (reviewer) corrects fields and proposes an outcome; a checker (a different user,
   enforced by user id) approves or returns it. Corrections create a new run, so originals are never overwritten.
10. **Outputs:** PDF report, SSE stage stream, replay ("re-run & compare", using current models).

## 5. Model inventory (`models/registry.json`, sha256-verified on load)

| Task | Model | Training data | Status |
|---|---|---|---|
| Field detector | `det_20261125_145801_yolov8s` | **synthetic CTS-style leaves only** (`synth-1.0.0`), 9 classes | active |
| Date digit CNN | `digits_20261125_231155` | MNIST + rendered fonts + synthetic date cells | active |
| Signature verifier | `sig_20261125_192107_cedar` | CEDAR (public) | active; one other candidate exists |
| Handwriting OCR | `microsoft/trocr-base-handwritten` | IAM (pre-trained, not fine-tuned) | HF cache |
| Printed OCR | `microsoft/trocr-base-printed` | pre-trained | HF cache |
| MICR | E-13B template matcher (GnuMICR font) | none | config |

Thresholds in `config/thresholds.yaml` are calibrated on **synthetic** validation data only. Date and figures have no
threshold (`null`), so they are never confident on their own.

## 6. CTS-2010 assumptions and dependencies

| Assumption | Where | Effect on another format |
|---|---|---|
| 202 × 92 mm leaf and fixed normalised field regions | `config/profiles/cts2010.yaml` | the template fallback misplaces bank-specific fields |
| Detector learnt only synthetic layouts | `models/detector/...` | real leaves add logos, security patterns, Hindi labels, barcodes, "SAN" numbers |
| 8 date boxes (DDMMYYYY) | `readers/date.py` `find_date_boxes` | holds for IDRBT (verified visually) |
| MICR layouts `synthetic_v1` and `india_cts` | `readers/micr.py` | the real order is `india_cts`; layouts that omit a field (seen on Canara leaves) do not match |
| IFSC format plus an optional master CSV | `readers/printed.py`, `config/readers.yaml` | real IFSCs (e.g. `UTIB…`) need the real master file to be checked |
| Fictional banks: `bank_codes` map, mock-bank accounts | `config/rules.yaml`, `mock_bank/seed.py` | real cheques give "account not found" → AC-* checks cannot pass |
| Synthetic-only threshold calibration | `config/thresholds.yaml` | confidence states are not calibrated for real scans |
| Date plausibility window and real clock | `readers.yaml`, rules RL-01/RL-02 | old real cheques (2009–2016) are stale, so decisions are dominated by RL-01 |
| `mode` is only presenting or paying | API `POST /cheques` | there is **no format field** anywhere (API, database, extraction) |

## 7. Roles and permissions (`core/auth.py` PERMISSIONS)

| Permission | Roles |
|---|---|
| upload | uploader, bank_admin |
| read | all five roles |
| review (maker) | reviewer, bank_admin |
| check | checker, bank_admin |
| audit | auditor, bank_admin |
| admin (replay, legacy `/scan`) | bank_admin |

- The UI shows `reviewer` as **"Receiver"**. This is a display label only; the backend role is unchanged.
- There is **no separate "receive / accept" action**. A cheque goes straight from upload into processing and the
  review queue.

## 8. Audit trail and Users tab

**What exists:**
- A hash-chained `AuditLog` with server-side `verify_chain()`.
- Per-cheque and global audit endpoints, and an auditor UI with filters, a detail drawer and a per-cheque timeline.
- A Settings page that shows **only the signed-in user's own** username and role.

**Attribution gaps against the new requirement:**
1. Identity is a **username string**. There is no user id, role or full name on audit rows, and there is only one
   account per role, so "which individual" cannot be answered.
2. **Replay is recorded with actor `"api"`**, not the bank admin who triggered it.
3. **Not audited:** sign-in (success or failure), report PDF downloads, image access, audit-log reads or exports,
   permission denials.
4. **No Users tab and no user-management API.** Users cannot be listed, created or deactivated.
5. `Cheque.uploaded_by` is stored but not returned by `GET /cheques`, so the uploader cannot be shown in lists.

## 9. Files likely to change in later phases

| Phase | Files |
|---|---|
| 3 (format identification) | new `cv_core/formats/` (format detector + profiles); `config/profiles/` (one profile per format or bank); `cv_core/field_detector.py` (profile selection) |
| 4 (common schema) | `cv_core/readers/base.py` (format and provenance fields); `core/db.py` (`Cheque.format`, `format_confidence`, migration in `_ensure_columns`); `core/orchestrator.py` (`result()`) |
| 5 (detection and OCR) | detector training data and `train_detector.py`; `cv_core/extraction.py`; `cv_core/readers/micr.py` (more layouts); `readers/printed.py` (IFSC location per bank) |
| 6 (loaders and training) | `synth/schema.py`-compatible GT for IDRBT; `eval/` loaders; `models/registry.json` |
| 7 (validation) | `validation/rules_catalogue.py` (format-aware applicability: `not_applicable` vs `not_checked`); `config/rules.yaml`; RL-03 alteration (IDRBT is an alteration dataset) |
| 8 (attribution and Users) | `core/db.py` (`User`: full_name, active, created_at; `AuditLog`: actor_user_id, actor_role, actor_name); `core/auth.py`; `core/review.py`; `api/main.py` (user endpoints, audit on login/report/replay); frontend `pages/` (Users tab), `lib/roles.ts`, `api.ts`; `frontend/vercel.json` |
| 9–10 | `eval/` (per-format reports), `tests/`, `scripts/start_all.ps1`, HF Space configuration |

## 10. Risks and potential breaking changes

| Risk | Mitigation |
|---|---|
| Adding a `format` field changes stored rows and API responses | additive columns with defaults (`cts2010`); keep existing response keys; the existing forward-only migration supports it |
| Retraining the detector on IDRBT could regress CTS-2010 | keep the current detector; register new models as *candidates*; evaluate both formats before activating |
| The audit hash chain must not break | add identity in the event **payload** or new columns with a chain-format version; never rewrite old rows; `verify_chain` must accept both forms |
| Per-user accounts replace one-account-per-role seeding | keep env seeding as bootstrap admin only; existing tokens stay valid until expiry |
| IDRBT images contain **real account numbers, IFSC codes and people's names** | keep the dataset local (now git-ignored), never upload it, mask account numbers in reports and UI |
| IDRBT dates (2009–2016) and the real clock make every cheque stale | evaluate with a per-cheque presentation clock (as `final_eval` does), never derived from labels |
| Deployment: new API paths are invisible on Vercel until rewritten | update `frontend/vercel.json` in the same change as the endpoint |
| 6 GB VRAM | load one TrOCR pair only; train small models; no large vision-language models |
| Small real data (28 printout + 112 IDRBT) | report per-format, per-bank metrics with n; split by writer to avoid memorisation |

---

## Phase 1 status and next step

Phase 1 is complete. Phase 2 (IDRBT inspection and preparation) has also been completed: see
`reports/idrbt/REPORT.md`. The proposed Phase 3 plan is at the end of that report.
