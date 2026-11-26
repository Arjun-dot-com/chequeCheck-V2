# ChequeCheck V2 — Phase 4 (rules, mock bank, decisions, persistence, API) and Phase 5 (signatures)

## Running the stack (PowerShell, from `chequeCheckV2/`)

```powershell
# 1. mock core bank (separate app + SQLite), seeded from the synthetic bank seed + demo accounts
.\venv\Scripts\python.exe -m mock_bank.seed --seed-json data/synth/v1/bank_seed.json --db data/mock_bank.db
$env:MOCK_BANK_DB = "data/mock_bank.db"; .\venv\Scripts\uvicorn.exe mock_bank.app:app --port 8001

# 2. main API (another terminal) — loads detector / TrOCR / MICR / signature on startup
$env:MOCK_BANK_URL = "http://127.0.0.1:8001"; .\venv\Scripts\uvicorn.exe app:app --port 8000

# 3. try it
curl.exe -F "file=@data/synth/v1/test/images/test_00000.jpg" -F "mode=paying" http://127.0.0.1:8000/cheques
curl.exe http://127.0.0.1:8000/cheques/<id>
curl.exe -N http://127.0.0.1:8000/cheques/<id>/events
curl.exe http://127.0.0.1:8000/health
```

Demo accounts (fictional bank, IFSC prefix `XDMO`): `902718365401` active, `902718365412` frozen,
`902718365423` stop payment on cheque `000123`, `902718365434` low balance. (Numbers avoid long runs of one
digit — see the repeated-digit cap in README "Known limitations".)

## API

| endpoint | notes |
|---|---|
| `POST /cheques` (multipart `file`, `mode=presenting|paying`) | 202 `{id}`; ≤ 10 MB; PNG/JPEG/PDF (page 1 only), magic bytes checked |
| `GET /cheques/{id}` | image size + sha256, quality metrics, fields (value, state, confidence, calibration, box, candidates, provenance), checks, decision (+ versions), risk |
| `GET /cheques/{id}/events` | SSE: one `stage` event per transition, then `done` |
| `POST /cheques/{id}/replay` | **re-run and compare (current models)**: re-runs every stage on the stored image with the *currently loaded* models/rules as a new run and returns the version / field / check / decision diff (it does not reload the originally recorded model versions); the original run is untouched |
| `POST /cheques/{id}/review` | maker-checker: `start` → IN_REVIEW, `submit` → REVIEWED, `check` (different user) → CHECKED |
| `GET /health` | readiness of detector, htr, printed, micr, signature, mock_bank + audit-chain verification |
| `POST /scan`, `GET /audit` | legacy V1 endpoints (adapter) |

Clients only see generic errors; details are logged with account numbers masked (`XXXXXXXX9012`).

## Stage machine (`core/orchestrator.py`)

`RECEIVED → QUALITY_OK → PREPROCESSED → DETECTED → EXTRACTED → VALIDATED → DECIDED (→ IN_REVIEW → REVIEWED → CHECKED)`.
IQ-01 failure → `DECIDED` with `RECAPTURE`. Field results are persisted before validation, so a retry
resumes from the persisted stage; a decided cheque is never re-decided by a retry. GPU work runs on a
`ThreadPoolExecutor(max_workers=1)`. In paying mode an APPROVED cheque is recorded at the bank as a
presentation (idempotent per cheque id; AC-06 ignores the cheque's own presentation on a re-run and compare).

## Rules (`validation/rules_catalogue.py`, `config/rules.yaml`, version `rules-1.0.0`)

IQ-01 · EX-01..07 · RL-01..04 · AC-01..06 · SG-01 · TM-02 — one class each. Outcomes:
`pass | fail_verified | fail_unverified | not_checked(reason) | not_applicable`. A failure that
depends on any non-confident field is `fail_unverified`. In presenting mode AC-*, SG-01, TM-02 are
`not_applicable`. Bank unreachable → AC-* `not_checked(component_unavailable: …)`.

Assumptions (documented, configurable):
* **Hard rules** = EX-01, RL-01 (as specified) **plus** AC-01/02/03/04/06 — otherwise a *verified*
  stop payment or insufficient funds would fall through the stated precedence to APPROVED.
* **Decision step 4 also catches any other failed check** (same reason).
* **Step 3 (ON_HOLD) only for a verified post-date**; an unverified one goes to review instead of
  holding against a possibly misread date.
* RL-03 (alteration) and RL-04 (bearer/crossing) have no detector yet: always
  `not_checked(component_unavailable)`, **optional** so they do not block every cheque; never `pass`.
* EX-04 master lookup and EX-06 bank-code mapping are optional; unknown → `not_checked`.

**EX-01 policy (fix sprint, rules-1.2.0).** Amount in figures becomes confident only by cross-field
corroboration with a confident amount in words (`cv_core/readers/corroboration.py`: a top-5 figures candidate
parsing to the same paise → `calibration: cross_field_corroboration`, `confidence: null`, the matching candidate
and rank recorded as evidence). A verified words≠figures mismatch therefore cannot occur automatically, and
`ex01_mismatch_always_review: true` makes EX-01 return `fail_unverified` for **every** mismatch → NEEDS_REVIEW,
never an automatic REJECTED. This is a deliberate safety trade-off: an automatic rejection would rest on a single
read. Humans confirm both amounts in review; a proposed REJECTED always requires a checker.

Decision precedence: see `validation/engine.py` docstring. Risk band (low/medium/high, uncalibrated)
from SG-01, AC-05, TM-02 only; `not_checked` there is never "low".

## Persistence (`core/db.py`, `data/app.db`)

`cheque`, `fieldresult` (+ full ReadResult provenance JSON), `checkresultrow`, `decisionrow` (+ pipeline,
rules, thresholds, readers, detector/htr/printed/micr versions, deciding rule), `review`, `user`,
`auditlog` (append-only; `hash = sha256(prev_hash + canonical row)`; `verify_chain()`; `/health`
reports it). Images are stored content-addressed in `data/store/<sha256>.<ext>`.

## Phase 5 — signature verification

* The V1 amount-image SNN comparison is removed (amounts: EX-01, AC-05). `/scan` still accepts
  `reference_amount` for frontend compatibility but ignores it.
* Data: CEDAR (55 signers) — `scripts/get_signature_data.md`; BHSig260 supported by the loader but must be
  obtained manually.
* Writer-independent split, V1 SigNet-style network + contrastive loss (unchanged), 105×105 inverted ink
  images, AMP. `train_signature.py` → `models/signature/<run_id>/best.pt`, registry entry (sha256),
  `reports/signature/<run_id>/`, and `config/thresholds.yaml → signature` (`calibrated (public dataset)`).
* Thresholds chosen on **validation signers**: `t_low` = largest distance with FAR ≤ 1 % (accept at/below),
  `t_high` = smallest distance with FRR ≤ 1 % (reject above); between = uncertain.
* SG-01: references fetched from the mock bank **over HTTP** (`/accounts/{no}/signatures`,
  `/signatures/{id}/image`); min distance per signatory; every required signatory must pass.
  `pass` / `fail_verified` (above t_high) / `fail_unverified` (uncertain band, or crop only from template
  fallback) / `not_checked(missing_reference | component_unavailable)`.
* `/health` shows `signature` ready only if the active checkpoint passes sha256 verification and the
  thresholds load.
* This is a visual-similarity signal measured on a public dataset — not a forensic or legal finding.
