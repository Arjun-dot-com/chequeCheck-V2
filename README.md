# ChequeCheck V2

A validator for **Indian CTS-2010-style cheques** (fictional banks / synthetic data in this repo). It reads
the cheque fields with **traceable, model-derived confidence**, runs instrument / account / signature checks
against a (mock) core bank, and outputs **Approved · Needs review · Rejected · On hold** (or *Recapture*)
with the rule that decided it and the reasons — then routes uncertain cases to a human reviewer and, where
required, a second-person checker. Student project; not production banking software.

## What it never claims

- It does **not** verify magnetic MICR ink — the MICR line is an **optical** read of the printed E-13B shapes.
- It does **not** check UV features, watermarks or paper security features.
- It does **not** make legal or forensic fraud determinations — at most a cheque is *flagged for review*;
  signatures get a *similarity* score against bank references, never "authentic".
- Its risk band is **not calibrated** (low / medium / high from three signals, labelled "uncalibrated").
- Field confidences are model scores; thresholds are calibrated on **synthetic** data only (`synthetic_only`),
  signature thresholds on the public CEDAR dataset only.

## Architecture

```
 Browser (React + Vite + Tailwind, served by the API)
   │  JWT, role checks server-side; SSE for stage progress
   ▼
 Main API :8000 (FastAPI, api/main.py) ──────────── SQLite data/app.db (SQLModel)
   │  POST /cheques → 202, single-worker GPU executor     cheques, field_results (+provenance),
   │                                                      check_results, decisions, reviews, users,
   ▼                                                      audit_log (sha256 hash chain)
 Orchestrator (core/orchestrator.py)                      images/crops: data/store/<sha256>.png
   RECEIVED → QUALITY_OK → PREPROCESSED → DETECTED → EXTRACTED → VALIDATED → DECIDED → (IN_REVIEW → REVIEWED → CHECKED)
   │
   ├─ IQ-01 image quality (blur / glare / resolution / skew) ──► RECAPTURE
   ├─ Extraction (cv_core/extraction.py)
   │     deskew (recorded affine) → YOLOv8s field detector (registry, sha256-verified) + CTS-2010 template fallback
   │     → readers: TrOCR-handwritten (payee, amount words/figures, date), TrOCR-printed (IFSC, account, bank),
   │       optical E-13B MICR template matcher; Indian amount-in-words grammar parser
   │     → each field: value, state (confident/uncertain/not_detected/unsupported), confidence, calibration, provenance
   ├─ Rules (validation/rules_catalogue.py): IQ · EX-01..07 · RL-01..04 · AC-01..06 · SG-01 · TM-02
   │     AC-*/SG-01 ──HTTP──► Mock core bank :8001 (mock_bank/, own SQLite): accounts, cheque books, stop payments,
   │                           Positive Pay, presentations, reference signatures
   │     SG-01: Siamese signature verifier (CEDAR-trained) vs bank references
   └─ Decision engine (validation/engine.py): fixed precedence, invariant "APPROVED ⇒ every critical field confident"
         → risk band (uncalibrated) → review queue → maker-checker → PDF report (core/report.py)
```

**Amount policy (deliberate safety trade-off).** The amount in figures is only marked confident by
*cross-field corroboration*: when the amount in words is confident and one of the top-5 figures candidates parses
to exactly the same paise (`calibration: cross_field_corroboration`, confidence left empty — no invented number).
Consequently a *verified* words≠figures mismatch can no longer arise automatically, and EX-01 is configured
(`ex01_mismatch_always_review: true`) so that **every words/figures mismatch goes to human review**, never to an
automatic REJECTED. A reviewer confirms both amounts; a proposed REJECTED always needs a second-person checker.

Money is always integer paise. Every check outcome is `pass | fail_verified | fail_unverified | not_checked(reason) |
not_applicable`; a failure that depends on any non-confident field is `fail_unverified`; `not_checked` is never
treated as pass or low risk.

## Install (fresh clone, Windows + PowerShell)

Prerequisites: Python 3.11, Node 20+, git, an NVIDIA GPU with a recent driver (CUDA 12.8+; CPU works but is slow).
Model weights, datasets and everything under `data/` are **not in git**.

```powershell
git clone <repo> chequeCheckV2; cd chequeCheckV2
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install torch==2.14.0 torchvision==0.29.0 --index-url https://download.pytorch.org/whl/cu130
.\venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\make_env.ps1        # .env with random secrets; prints the 5 passwords
cd frontend; npm ci; npm run build; cd ..

# data: fonts, then the synthetic dataset + mock-bank seed
.\venv\Scripts\python.exe -m synth.download_fonts
.\venv\Scripts\python.exe -m synth.generate --config config/synth.yaml --n-train 200   # quick (~1 min): enough to run the app + demo
# .\venv\Scripts\python.exe -m synth.generate --config config/synth.yaml             # full 4000/500/500 (~10 min): needed to train/evaluate
```

**Models** — pick one:

- **Download** the released weights: `powershell -ExecutionPolicy Bypass -File scripts\fetch_models.ps1`
  (see "Running from a fresh clone" below).
- **Copy** an existing `models\` folder (`models\detector\<run>\…`, `models\signature\<run>\…`) from a machine that
  trained them. `models\registry.json` (in git) records each file's sha256; a file that does not match is refused.
- **Train** them (registers + activates automatically if they pass the gates):

  ```powershell
  .\venv\Scripts\python.exe train_detector.py --time-hours 1      # YOLOv8s @1024, ~20 min/5 epochs on a 6 GB laptop GPU
  # signature data: see scripts\get_signature_data.md (CEDAR download + extract), then
  .\venv\Scripts\python.exe train_signature.py                    # ~3 min
  .\venv\Scripts\python.exe train_digits.py                       # date-digit CNN (MNIST + train fonts), ~3 min
  .\venv\Scripts\python.exe calibrate_thresholds.py               # optional: re-calibrate field thresholds on synthetic VAL (~25 min)
  ```

The TrOCR models (`microsoft/trocr-base-handwritten`, `-printed`, ~1.3 GB each) download from Hugging Face on first start.
Missing components are reported by `/health` and only their checks degrade (e.g. no signature model → SG-01 `not_checked`).

## Running from a fresh clone

The shortest path from `git clone` to a working demo, **without training anything** (weights come from a GitHub
Release and are sha256-checked against `models/registry.json`, which is in git):

```powershell
git clone https://github.com/Arjun-dot-com/chequeCheck-V2.git chequeCheckV2; cd chequeCheckV2
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install torch==2.14.0 torchvision==0.29.0 --index-url https://download.pytorch.org/whl/cu130
.\venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\make_env.ps1                 # .env with random secrets
cd frontend; npm ci; npm run build; cd ..

powershell -ExecutionPolicy Bypass -File scripts\fetch_models.ps1             # detector, signature, date-digit CNN (sha256-verified)
.\venv\Scripts\python.exe -m synth.download_fonts
.\venv\Scripts\python.exe -m synth.generate --config config/synth.yaml --n-train 200   # small synthetic set + mock-bank seed (~1 min)
powershell -ExecutionPolicy Bypass -File scripts\seed_demo.ps1 -Date 2026-11-26   # mock bank + demo cheques (omit -Date for today)
powershell -ExecutionPolicy Bypass -File scripts\start_all.ps1
```

- `fetch_models.ps1` downloads `<task>__<version>.pt` assets from release `models-v1`; a file whose sha256 differs
  from the registry is deleted and the script exits 1 (the app then reports that component unavailable in `/health`).
- The release is created by the maintainer with `scripts\package_models.ps1` (it prints the `gh release create` command).
- `seed_demo.ps1 -Date YYYY-MM-DD` regenerates `demo\cases\*.png` deterministically (same date + same seed → identical
  bytes). Stale / post-dated cases are relative to that date, so for a live demo use today's date (the default).
- TrOCR weights download from Hugging Face on first API start (~1.3 GB each).
- `scripts\reset_app_db.ps1` empties the app database (keeps a timestamped backup in `data\backup\`).

## Run

```powershell
powershell -ExecutionPolicy Bypass -File scripts\seed_demo.ps1        # seed mock bank + generate today's demo cheques
powershell -ExecutionPolicy Bypass -File scripts\start_all.ps1        # mock bank :8001 + API/UI :8000
# open http://127.0.0.1:8000/  — users: uploader, reviewer, checker, bank_admin, auditor (passwords in .env)
powershell -ExecutionPolicy Bypass -File scripts\stop_all.ps1
```

Hosted demo: `scripts\tunnel.ps1` runs `cloudflared tunnel --url http://localhost:8000` (install cloudflared first).
The app is served **from your laptop**: it must stay on, awake and online during the demo; the URL changes on every restart.

Demo cheques (`demo\cases\`, regenerated for today's date by `seed_demo.ps1`; check them with
`.\venv\Scripts\python.exe -m demo.verify_demo` → `demo\VERIFY_REPORT.md`):

`python -m demo.make_demo --date 2026-11-26` reproduces a given day's set byte-for-byte (all randomness is seeded).
*Intended* is what the **system** should decide on its own; *human* is how a reviewer (+ checker) resolves it.
The current automatic / after-review results are in `demo\VERIFY_REPORT.md`.

| file | mode | intended (system) | human resolution |
|---|---|---|---|
| approved | presenting | APPROVED | — (or reviewer confirms any field the models were unsure of) |
| review_words_ne_figures_large | presenting | NEEDS_REVIEW (EX-01) | reviewer proposes REJECTED, checker confirms |
| review_words_ne_figures | presenting | NEEDS_REVIEW (EX-01) | reviewer proposes REJECTED, checker confirms |
| rejected_stale | presenting | REJECTED (RL-01) | — |
| on_hold_postdated | presenting | ON_HOLD (RL-02) | — |
| rejected_stop_payment | paying | REJECTED (AC-03) | — |
| review_signature_missing_reference | paying | NEEDS_REVIEW (SG-01) | reviewer decides |
| review_positive_pay_mismatch | paying | NEEDS_REVIEW (AC-05) | reviewer decides |

Both words≠figures cases are *intended* to reach review (rules-1.2.0, `ex01_mismatch_always_review`): amount in
figures is only ever confident by agreeing with the words, so an automatic "verified mismatch" would rest on a single
read. Earlier versions listed the large mismatch as an automatic REJECTED; that is no longer the policy.

## Deployment (Vercel + Hugging Face Space)

* **Frontend:** Vercel, built from `frontend/` with `npm run build` into `dist`. API calls use relative paths, which
  `frontend/vercel.json` proxies to the Space; no frontend environment variables or secrets.
* **Backend:** Hugging Face Space (`deploy/hf_space/` = Space README, `hf_app.py`, pinned requirements), updated
  with `scripts/sync_hf_space.py` (copies the runtime only, never datasets; never pushes).
* **Secrets** live in the Space settings (`CHEQUECHECK_JWT_SECRET`, …). Enable **persistent storage**, or users and
  the audit log are lost on restart.

Full guide, environment variables and troubleshooting: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -q        # ~300 tests; real-model end-to-end tests auto-skip without GPU/models
```

## Evaluation (summary — full report: `reports/final/REPORT.md`)

See [`reports/final/REPORT.md`](reports/final/REPORT.md) for the V1-vs-V2 tables, sample sizes and decision metrics, and [`reports/final/BEFORE_AFTER.md`](reports/final/BEFORE_AFTER.md) for the fix-sprint before/after.

**Everything below is on synthetic data** (test split n = 500, handwriting fonts unseen in training). There is **no
real-cheque result yet**: the printout set (real handwriting) has n = 0 until it is photographed.

| | V1 | V2 |
|---|---|---|
| cheques with ≥ 1 critical field marked confident but wrong | 0% (V1 detected nothing); 63.6% with V1's recogniser on perfect boxes | **1.8%** |
| field detector (held-out fonts) | mAP50 ≈ 0.03 (V1 training stopped early) | mAP50 0.995 / mAP50-95 0.938 |
| amount from words: confident · accurate when confident | – | 61.8% · 98.1% |
| amount from figures: confident · accurate when confident | – | 20.6% · 100% (only by cross-field corroboration with the words) |
| date: confident | – | **0%** — the digit CNN reads dates well (98.3% when its val threshold was applied) but that threshold added 1.6% silent date errors on test, so it was reverted: dates always go to a reviewer |
| account number: confident · accurate when confident | – | 97.6% · 99.4% |
| automation rate (decided without a human) | – | presenting **0%**; paying **2.8%** (14 automatic REJECTED on verified account checks) |
| automated decisions that disagree with the ground-truth decision | – | **0** (rules-1.2.0; rules-1.0.0 had 2 wrong of 19 auto-rejections → fixed) |
| signature verifier (CEDAR, unseen signers) | untrained | EER 0.218; 96% of genuine pairs land in the "uncertain" band |
| latency / VRAM (RTX 4050 laptop) | – | p50 2.2 s, p95 3.1 s per cheque · 1.7 GB peak |

Honest reading: V2 rarely says something confidently wrong, but it is not yet able to decide on its own — the
handwriting recogniser is too weak on figures on its own, dates are not yet safe enough to auto-accept, and the signature model too weak to pass or fail most
signatures. It is a **review-assistant** today: it pre-reads, checks the bank, explains why a cheque needs a human,
and enforces maker-checker. The demo set and the reviewer flow show every decision path.

## Known limitations

- **Repeated-digit cap on account numbers.** An account number read with a run of more than 3 identical digits
  (`config/readers.yaml → account_number.max_repeat_run_for_confident`) is capped at *uncertain*, whatever the model
  score: the printed recogniser was seen to drop repeats (`900000000003` read as `9000000003` at 0.94), and the
  synthetic calibration data rarely contains such runs. Real accounts like `500000000123` therefore always go to review
  for the account number. The demo accounts (`9027183654xx`) deliberately avoid long runs.
- Amount in figures is never confident on its own (only by corroboration with the words); words≠figures always goes
  to review.
- All thresholds are calibrated on synthetic data only; no real-cheque evaluation yet.
- Signature verification lands most genuine pairs in the uncertain band (CEDAR EER 0.218).

## Repository map

| path | what |
|---|---|
| `synth/` | synthetic CTS-2010-style cheque generator, blank printable templates, printout loader |
| `eval/` | evaluation harness (P1), V1 adapter, P3 runner, final evaluation + report |
| `cv_core/` | geometry, field detector + registry, readers (`readers/`), signature verifier (`signature/`), extraction, legacy V1 adapter |
| `validation/` | rules engine, rule catalogue, decision engine (V1 modules kept for its tests) |
| `core/` | persistence + audit chain, orchestrator, review/maker-checker, auth, PDF report, bank client, rate limiter |
| `api/`, `app.py` | FastAPI app (`uvicorn app:app`) |
| `mock_bank/` | mock core bank app + seed |
| `frontend/` | React UI |
| `demo/` | demo cheque generator + verifier |
| `config/` | versioned YAML: synth, detector, readers, thresholds, rules, signature, eval, app, CTS-2010 profile |
| `docs/` | per-phase design notes |

## Future work (deferred from the spec)

- Redis (rate limiting / queues), Postgres (main DB), MinIO/S3 (image store) behind the existing interfaces.
- Image-forensics tampering detection (TM-01) — RL-03 alteration is a `not_checked` stub today.
- A calibrated numeric risk score (needs labelled real outcomes); today only an uncalibrated band.
- Vision-LLM second opinion (the cascade hook exists, disabled; the Qwen2.5-VL benchmark was not done).
- A real-cheque evaluation set (photographed printouts + consented real samples) and calibration on it.
- Fine-tuned handwriting recogniser for amounts in figures and dates (the main automation bottleneck).
- Hindi / regional-script fields (BHSig260 for signatures is supported by the loader but not trained).
- International cheque formats / other clearing systems.

## Docs

`docs/V2_PHASE1.md` (synthetic data + eval harness) · `docs/V2_PHASE2_3.md` (detector, readers, confidence) ·
`docs/V2_PHASE4_5.md` (rules, mock bank, decisions, persistence, signatures) · `docs/V2_PHASE6.md` (UI, review, PDF) ·
`FRONTEND_NOTES.md` (legacy `/scan` response) · `TECHNICAL_NOTES.md` (V1 notes, historical).
