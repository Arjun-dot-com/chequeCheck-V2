# ChequeCheck V2 — Phase 6: front end, review + maker-checker, PDF report

## Run it (PowerShell, from `chequeCheckV2/`)

```powershell
# one-off
copy .env.example .env        # then set a JWT secret + a password per role (a generated .env may already exist)
cd frontend; npm install; npm run build; cd ..          # -> frontend/dist, served by FastAPI at http://127.0.0.1:8000/

# every time (two terminals)
.\venv\Scripts\python.exe -m mock_bank.seed              # only when you want a fresh bank
$env:MOCK_BANK_DB="data/mock_bank.db"; .\venv\Scripts\python.exe -m uvicorn mock_bank.app:app --port 8001
$env:MOCK_BANK_URL="http://127.0.0.1:8001"; .\venv\Scripts\python.exe -m uvicorn app:app --port 8000
# open http://127.0.0.1:8000/  (dev UI with hot reload: cd frontend; npm run dev  -> http://localhost:5173)
```

Users (username = role): `uploader`, `reviewer`, `checker`, `bank_admin`, `auditor`; passwords are the
`CHEQUECHECK_PASSWORD_<ROLE>` values in `.env` (gitignored). Tokens last 8 h.

## Roles (enforced server-side on every endpoint — `core/auth.py`)

| permission | roles | endpoints |
|---|---|---|
| upload | uploader, bank_admin | `POST /cheques` |
| read | all | `GET /cheques`, `/cheques/{id}`, `/image`, `/report.pdf`, `/review-history`, `/health`, SSE token |
| review | reviewer, bank_admin | `GET /review-queue`, `POST /cheques/{id}/review` |
| check | checker, bank_admin | `GET /checker-queue`, `POST /cheques/{id}/check` |
| audit | auditor, bank_admin | `GET /cheques/{id}/audit`, `GET /audit` |
| admin | bank_admin | `POST /cheques/{id}/replay` (re-run and compare, current models), legacy `POST /scan` |

`GET /healthz` (liveness) and `POST /auth/login` are the only unauthenticated endpoints. The SSE stream
takes a 15-minute `events`-scoped token in the query string (EventSource cannot send headers).

## Review and maker-checker (`core/review.py`)

1. Review queue = cheques whose system decision is NEEDS_REVIEW, oldest first.
2. The reviewer may correct payee, amounts (entered in rupees in the UI, sent as integer paise), date,
   account number, IFSC, cheque number — **each with a reason** — and proposes APPROVED / REJECTED / ON_HOLD
   with a reason.
3. Corrections create a **new run** of field rows (`calibration: human_review`, confidence `null`, a
   `human_correction` provenance step with the previous value); run 0 is never changed. Rules + decision are
   re-run on the corrected values and stored for that run.
4. If the corrected-run decision is REJECTED (a hard rule fails on confirmed values) or ON_HOLD (verified
   post-date), only that outcome can be proposed — humans cannot approve past a hard rule.
5. A checker is required when amount ≥ `config/rules.yaml → review.checker_amount_limit_paise`
   (default ₹1,00,000), for every proposed REJECTED, and when the amount is unknown. The checker must be a
   different user (server-side). Approve → `CHECKED` with the final outcome; send back → review queue.
6. A final APPROVED in paying mode records the presentation at the mock bank (duplicate protection).

## PDF report (`GET /cheques/{id}/report.pdf`, `core/report.py`)

Annotated image (boxes by field state), fields with state / confidence / calibration, every check with
outcome + reason, system decision + deciding rule (original and after corrections), human final outcome,
review history, versions, input sha256, audit-chain status, and a fixed footer listing what is NOT verified
(magnetic MICR ink, UV/watermark/paper, legal/forensic fraud determination, risk calibration). Account
numbers are masked except the last 4 digits.
