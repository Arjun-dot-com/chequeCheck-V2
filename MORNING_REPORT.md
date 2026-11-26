# Morning report: fix sprint, unattended run (2026-11-26)

Branch `fix-sprint`, all commits local, **nothing pushed**.

| commit | item |
|---|---|
| `af4b47f` | 1. Cross-field corroboration for amount in figures; EX-01 mismatches always reviewed (before tonight) |
| `0ee4a5d` | 2. Date digit CNN; date window; recalibrated date threshold (before tonight; threshold reverted in item 3) |
| `2bdc895` | 3. Final evaluation re-run; date threshold reverted after silent-error rise |
| `96a95da` | 4. Demo: cap-safe account numbers, mismatch cases intended for review, `--date` |
| `3f9ad83` | 5. Quick fixes: log masking, SG-01 reason, detached start, wording, dead code |
| `6c0cfcc` | 6. Fresh-clone path: fetch/package model weights, deterministic demo script |
| (this file) | 7. App DB reset (no tracked files change, because `data/` is git-ignored) + this report |

## 1. Item status

| item | status | notes |
|---|---|---|
| 3. Re-run final eval, before/after | **done, with a revert** | Attempt 1 raised silent errors, so the date threshold was reverted and the eval re-run. Details in §5. |
| 4. Demo cases | **done** | New demo accounts `902718365401/412/423/434`. The repeated-digit cap is documented under README "Known limitations". Both words≠figures cases are now *intended* NEEDS_REVIEW, and the human resolution is REJECTED with a checker. All 8 cases re-run (§3). |
| 5. Quick fixes | **done** | Log masking was tested with uvicorn's real formatters. SG-01 no longer repeats its prefix. `start_all.ps1` was verified piped and redirected: it returned in 28 s, the API was healthy and the logs had no "Logging error". "replay" is renamed to "re-run and compare (current models)". V1 notes are marked historical. The dead method is removed. |
| 6. fetch_models / README / deterministic demo | **done** | `fetch_models.ps1` was tested offline (all 3 models verified) and against a missing release (404 reported, existing files untouched, exit 1). `seed_demo.ps1 -Date 2026-11-26` reproduces the verified demo images byte for byte. The README has a new "Running from a fresh clone" section. |
| 7. Reset app DB | **done** | Copy at `data/app.db.bak-20261126`. `scripts/reset_app_db.ps1` moved the DB (and `data/store/`) to `data/backup/20261126-091110/`. The stack then started cleanly, re-created an empty DB with only the 5 users, and was stopped. |

## 2. Before / after evaluation (synthetic test split, n = 500, held-out handwriting fonts)

"Before" is the pre-sprint final run (rules-1.1.0). "After" is the kept re-run (rules-1.2.0, thresholds-1.1.1: corroboration on, digit CNN reading dates, date threshold null).
The full table is in `reports/final/BEFORE_AFTER.md`.

| field | confident share | accuracy when confident | silent error |
|---|---|---|---|
| payee | 10.8% → 10.8% | 100% → 100% | 0.0% → 0.0% |
| account_number | 97.6% → 97.6% | 99.4% → 99.4% | 0.6% → 0.6% |
| ifsc | 88.8% → 88.8% | 97.5% → 97.5% | n/a (not critical) |
| micr_line | 70.8% → 70.8% | 97.5% → 97.5% | n/a (not critical) |
| amount (words) | 61.8% → 61.8% | 98.1% → 98.1% | 1.2% → 1.2% |
| amount (figures) | **0.0% → 20.6%** | n/a → **100%** | 0.0% → 0.0% |
| date | 0.0% → 0.0% | n/a → n/a | 0.0% → 0.0% |
| cheque_number | 70.8% → 70.8% | 100% → 100% | 0.0% → 0.0% |

Cheques with at least one silent critical error: **1.8% → 1.8%**.

| mode | automation rate | automated cheques | wrong automatic decisions |
|---|---|---|---|
| presenting | 0.0% → 0.0% | 0 → 0 | 0 → **0** |
| paying | 0.0% → **2.8%** | 0 → 14 (all REJECTED on verified account checks) | 0 → **0** |

Latency p50 2.2 s, p95 3.1 s per cheque; peak VRAM 1.7 GB. Ignore the reported mean of 57 s: the laptop slept during the overnight run (00:29 → 08:27).

**Reverted attempt (kept for the record in `reports/final/attempt1_date_threshold/`).** With the val-calibrated date threshold (0.100452):
- Dates were confident on 93.4% of cheques, at 98.3% accuracy.
- Silent date errors rose from 0% to **1.6%**.
- Cheques with a silent critical error rose from 1.8% to **3.4%**.
- Automation rose to 1.6% (presenting) and 2.8% (paying), with 0 wrong automatic decisions.

## 3. Demo table (real models + mock bank over HTTP, 2026-11-26)

| case | mode | intended (system) | automatic (deciding rule) | after review (final) |
|---|---|---|---|---|
| approved | presenting | APPROVED | NEEDS_REVIEW (field:date) | APPROVED (reviewer confirms the date) |
| review_words_ne_figures_large | presenting | NEEDS_REVIEW | NEEDS_REVIEW (EX-01) ✓ | REJECTED (reviewer + checker) |
| review_words_ne_figures | presenting | NEEDS_REVIEW | NEEDS_REVIEW (EX-01) ✓ | REJECTED (reviewer + checker) |
| rejected_stale | presenting | REJECTED | NEEDS_REVIEW (RL-01 unverified, date uncertain) | REJECTED (reviewer + checker) |
| on_hold_postdated | presenting | ON_HOLD | NEEDS_REVIEW (field:date) | ON_HOLD (reviewer confirms the date) |
| rejected_stop_payment | paying | REJECTED | **REJECTED (AC-03)** ✓ | — |
| review_signature_missing_reference | paying | NEEDS_REVIEW | NEEDS_REVIEW (SG-01) ✓ | — |
| review_positive_pay_mismatch | paying | NEEDS_REVIEW | NEEDS_REVIEW (field:payee; AC-05 fail_unverified) ✓ | — |

All 8 cases reach their intended outcome, either automatically (5) or after human review (3). The three that need a human are the ones whose date is no longer auto-confident since the revert.

The stop-payment case is now decided automatically: the old account `900000000003` hit the repeated-digit cap, the new one doesn't.

Two intended outcomes changed from earlier versions:
- `rejected_words_ne_figures`, renamed `review_words_ne_figures_large`, is now intended NEEDS_REVIEW. Under rules-1.2.0 a words/figures mismatch is never rejected automatically.
- The Positive Pay case is decided by the uncertain payee rather than AC-05. Its outcome, NEEDS_REVIEW, is the same.

## 4. Test suite

`313 passed, 1 warning in 116.15s` (the warning is the starlette/httpx deprecation). The full suite ran and passed before every commit.

## 5. Reverted, skipped, assumed

**Reverted**
- The date threshold went back to `null` (`config/thresholds.yaml`, now thresholds-1.1.1), because silent errors rose (§2).
- The digit CNN stays as the date reader, so reviewers get better date candidates, but no date is confident automatically.
- To bring automatic dates back later, calibrate on a validation set closer to test, for example held-out fonts in val, or use a stricter target. Then re-run `eval.final_eval` and `eval.compare_runs`.

**Skipped**
- The optional item-2 extension (digit CNN for amount in figures) was not done. Figures become confident only by corroborating the words.

**Assumptions**
- I treated "silent errors went up" strictly, meaning any field or the cheque-level rate rose. The date threshold alone explained the rise, so only it was reverted. Corroboration was kept: 0% silent errors on figures.
- The demo cases' human resolution for words≠figures is REJECTED, with a mandatory checker.
- Demo PNGs stay git-ignored (rule 9) and are reproduced with `seed_demo.ps1 -Date 2026-11-26`.
- `fetch_models.ps1` now forces TLS 1.2. Windows PowerShell 5.1 otherwise fails against GitHub with "connection closed".

**Background processes:** none left running. The eval finished, and the servers started for the checks were stopped (ports 8000 and 8001 are free).

**Settings change outside the repo:** at your request I added allow rules (Bash, PowerShell, Edit, Write, Read, Glob, Grep) and a deny on `git push` to `OPENCV/.claude/settings.local.json`. Remove them if you want permission prompts back.

## Things you must do manually

1. **Upload the model weights.**
   - Run `powershell -ExecutionPolicy Bypass -File scripts\package_models.ps1`, then run the `gh release create models-v1 ...` command it prints.
   - The repo (or the release) must be **public** for `fetch_models.ps1` to download without auth. Otherwise it gets a 404.
2. **Review and push** `fix-sprint`: `git push -u origin fix-sprint`.
3. **On demo day**, if it isn't 2026-11-26, run `scripts\seed_demo.ps1`. It reseeds the mock bank and regenerates the demo for that day, because the stale and post-dated cases depend on the date. `data/mock_bank.db` is already reseeded with the new demo accounts.
4. Still open from before:
   - Photograph the printout set (real-cheque evaluation, n = 0 today).
   - Obtain BHSig260 if you want Hindi signatures.
