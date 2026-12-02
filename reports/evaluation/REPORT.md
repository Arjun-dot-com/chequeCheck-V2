# Phase 9 — Evaluation report

Baseline = **baseline HEAD 876aaa2** (the last commit before Phases 1–8, run from a git worktree with the same model weights). Current = **current working tree**. Both ran over the SAME 183 test images (reports/evaluation/manifest.json) with the same scoring code (eval/p9_eval.py); 'today' fixed at 2026-12-02.

Every number is per dataset. No combined score is reported on its own. A field is scored only where ground truth exists, and the label source is named (`generator`, `source_metadata` = shipped transcription, `derived_rule`, `assistant_transcribed`).

## 1. Format identification (current; the baseline had none)

| dataset | n | correct | unknown | wrong known format |
|---|---|---|---|---|
| CTS-2010 synthetic (test, held-out fonts) | 500 | 491/500 (98.2%) | 9 | 0 |
| CTS-2010 printouts (test, writer 2) | 13 | 13/13 (100.0%) | 0 | 0 |
| IDRBT (v2 test, held-out writers) | 49 | 45/49 (91.8%) | 4 | 0 |

IDRBT bank layout correct when identified: 45/45. Reference leaves of the format index excluded: 1.

**Confusion matrix** (rows = truth, columns = prediction):

| truth \ predicted | cts2010 | idrbt | unknown |
|---|---|---|---|
| cts2010 | 504 | 0 | 9 |
| idrbt | 0 | 45 | 4 |
| not_a_supported_layout | 1 | 0 | 12 |

**Unknown-format handling** (constructed negatives: text page, blank page, noise, upside-down leaves): 12/13 reported unknown. Assigned a format: `upside_down:cts2010_synthetic/test_00001` → cts2010_synthetic (similarity 0.626).

## 2. Field detection — CTS-2010 synthetic test (generator boxes; same detector in baseline and current)

Detector `field_detector:det_20261125_145801_yolov8s`; overall P 0.999, R 1.000, mAP50 0.995, mAP50-95 0.938.

| field | precision | recall | mAP50 | mAP50-95 |
|---|---|---|---|---|
| bank_block | 0.999 | 1.000 | 0.995 | 0.991 |
| ifsc | 0.999 | 1.000 | 0.995 | 0.935 |
| account_number | 0.999 | 1.000 | 0.995 | 0.939 |
| payee | 0.999 | 1.000 | 0.995 | 0.909 |
| amount_words | 1.000 | 0.997 | 0.995 | 0.909 |
| amount_figures | 0.999 | 1.000 | 0.995 | 0.924 |
| date | 0.998 | 1.000 | 0.995 | 0.995 |
| signature | 1.000 | 1.000 | 0.995 | 0.928 |
| micr_line | 1.000 | 1.000 | 0.995 | 0.914 |

IDRBT and printouts: **detection accuracy not evaluated** (no human boxes). Detection presence / template fallback on those sets is in §5.

## 3. Reading accuracy per dataset and field (baseline → current)

`exact` = normalised value equals the truth (payee: normalised text; MICR: cheque number). `confident wrong` = the reader marked the field confident but it was wrong (the dangerous case). CER/WER only where the label is the text as written.

### CTS-2010 synthetic (test, held-out fonts) — n = 120

| field | label source | exact (baseline) | exact (current) | Δ | confident wrong (b → c) | CER (b → c) | WER (b → c) | not detected (b → c) |
|---|---|---|---|---|---|---|---|---|
| Payee | generator | 84/120 (70.0%) | 84/120 (70.0%) | 0 | 0 → 0 | 0.046 → 0.046 | 0.181 → 0.181 | 0 → 0 |
| Amount (words) | generator | 94/120 (78.3%) | 94/120 (78.3%) | 0 | 2 → 2 | 0.196 → 0.196 | 0.43 → 0.43 | 0 → 0 |
| Amount (figures) | generator | 51/120 (42.5%) | 51/120 (42.5%) | 0 | 0 → 0 | 0.329 → 0.329 | 1.358 → 1.358 | 0 → 0 |
| Date | generator | 116/120 (96.7%) | 116/120 (96.7%) | 0 | 0 → 0 | 0.026 → 0.026 | 0.083 → 0.083 | 0 → 0 |
| IFSC | generator | 116/120 (96.7%) | 116/120 (96.7%) | 0 | 2 → 2 | 0.003 → 0.003 | 0.033 → 0.033 | 0 → 0 |
| Account number | generator | 119/120 (99.2%) | 119/120 (99.2%) | 0 | 1 → 1 | 0.001 → 0.001 | 0.008 → 0.008 | 0 → 0 |
| MICR cheque number | generator | 95/120 (79.2%) | 95/120 (79.2%) | 0 | 0 → 0 | 0.063 → 0.063 | 0.163 → 0.163 | 0 → 0 |

Amount agreement (words = figures = truth): 49/120 (40.8%) → 49/120 (40.8%); words and figures agreeing on a WRONG amount: 0 → 0.
Decisions: baseline {'NEEDS_REVIEW': 120} → current {'NEEDS_REVIEW': 120}. **Approved with a wrong critical value: 0 → 0.**
Payee token recall: 0.883 → 0.883.

### CTS-2010 printouts (test, writer 2) — n = 13

| field | label source | exact (baseline) | exact (current) | Δ | confident wrong (b → c) | CER (b → c) | WER (b → c) | not detected (b → c) |
|---|---|---|---|---|---|---|---|---|
| Payee | source_metadata | 1/13 (7.7%) | 1/13 (7.7%) | 0 | 0 → 0 | 0.469 → 0.469 | 0.808 → 0.808 | 0 → 0 |
| Amount (words) | source_metadata | 5/13 (38.5%) | 5/13 (38.5%) | 0 | 0 → 0 | 0.265 → 0.265 | 0.451 → 0.451 | 0 → 0 |
| Amount (figures) | source_metadata | 2/13 (15.4%) | 2/13 (15.4%) | 0 | 0 → 0 | 0.549 → 0.549 | 1.692 → 1.692 | 0 → 0 |
| Date | source_metadata | 5/12 (41.7%) | 5/12 (41.7%) | 0 | 0 → 0 | 0.298 → 0.298 | 0.846 → 0.846 | 0 → 0 |
| IFSC | source_metadata | 9/13 (69.2%) | 9/13 (69.2%) | 0 | 0 → 0 | 0.112 → 0.112 | 0.385 → 0.385 | 0 → 0 |
| Account number | source_metadata | 13/13 (100.0%) | 13/13 (100.0%) | 0 | 0 → 0 | 0.0 → 0.0 | 0.0 → 0.0 | 0 → 0 |
| MICR cheque number | source_metadata | 2/13 (15.4%) | 2/13 (15.4%) | 0 | 0 → 0 | 0.456 → 0.456 | 0.962 → 0.962 | 0 → 0 |

Amount agreement (words = figures = truth): 0/13 (0.0%) → 0/13 (0.0%); words and figures agreeing on a WRONG amount: 0 → 0.
Decisions: baseline {'NEEDS_REVIEW': 13} → current {'NEEDS_REVIEW': 13}. **Approved with a wrong critical value: 0 → 0.**
Payee token recall: 0.154 → 0.154.

### IDRBT (v2 test, held-out writers) — n = 50

| field | label source | exact (baseline) | exact (current) | Δ | confident wrong (b → c) | CER (b → c) | WER (b → c) | not detected (b → c) |
|---|---|---|---|---|---|---|---|---|
| Payee | source_metadata | unevaluated | unevaluated | — | — | — | — | 0 → 2 — payee token recall 0.155 → 0.178 |
| Amount (words) | derived_rule | 4/45 (8.9%) | 4/45 (8.9%) | 0 | 0 → 0 | None → — | None → — | 0 → 0 |
| Amount (figures) | derived_rule | 12/45 (26.7%) | 9/45 (20.0%) | -3 | 0 → 0 | None → — | None → — | 0 → 0 |
| IFSC | assistant_transcribed | 43/50 (86.0%) | 46/50 (92.0%) | +3 | 0 → 0 | None → — | None → — | 0 → 0 |
| Account number | assistant_transcribed | 44/50 (88.0%) | 44/50 (88.0%) | 0 | 0 → 0 | None → — | None → — | 0 → 6 |
| MICR cheque number | source_metadata | 14/50 (28.0%) | 14/50 (28.0%) | 0 | 0 → 0 | None → — | None → — | 3 → 3 |

Amount agreement (words = figures = truth): 3/45 (6.7%) → 3/45 (6.7%); words and figures agreeing on a WRONG amount: 0 → 0.
Decisions: baseline {'NEEDS_REVIEW': 50} → current {'NEEDS_REVIEW': 50}. **Approved with a wrong critical value: 0 → 0.**
Payee token recall: 0.155 → 0.178.

## 4. Unavailable ground truth (reported as unevaluated)

* **idrbt — date**: no transcription in the source metadata (annotation workflow exists; no human labels yet)
* **idrbt — payee exact match**: only per-writer text exists, not the combined payee as written; token recall reported instead
* **idrbt — amount CER/WER**: the combined words text is derived by rule, not transcribed as written
* **idrbt — ifsc / account_number**: scored, but against ASSISTANT transcriptions (one per bank), not human labels
* **idrbt — field detection**: no human bounding boxes
* **cts2010_printout — field detection**: no bounding boxes
* **all — signature verification**: presenting mode only in this evaluation; no signatory labels for IDRBT/printouts
## 5. Known failure cases (current)

**CTS-2010 synthetic (test, held-out fonts)** — confident-but-wrong amount/date reads: 2; critical fields not detected: 0; template-fallback boxes: 0.

* `cts2010_synthetic/test_00077` — Amount (words) confident but wrong: read 886000, truth 886600
* `cts2010_synthetic/test_00101` — Amount (words) confident but wrong: read 944000, truth 944500

**CTS-2010 printouts (test, writer 2)** — confident-but-wrong amount/date reads: 0; critical fields not detected: 0; template-fallback boxes: 0.


**IDRBT (v2 test, held-out writers)** — confident-but-wrong amount/date reads: 0; critical fields not detected: 5; template-fallback boxes: 37.



## 6. What the numbers say (analysis)

* **CTS-2010 did not regress.** Every reading metric on the synthetic test set and on the printouts is identical between
  the baseline commit and the current tree: exact matches, confident-wrong counts, CER and WER. The Phase 3–8 changes
  (format identification, IDRBT fallback profiles, IFSC parser, MICR layout, format-aware rules) left CTS-2010 readings
  untouched. The detector is the same model in both versions.
* **IDRBT:**
  * IFSC is better: 43 → 46/50, from the Phase 5 parser fix.
  * Amount in figures is **worse: 12 → 9/45.** All three losses are Axis leaves where the detector found no figures
    box. The baseline then used the CTS-2010 template, which happened to cover the digits. The current version uses the
    IDRBT layout template (Phase 3, `config/profiles/idrbt.yaml`), whose figures box is about 100 px narrower and clips
    them. Found on the test split, so it is **reported, not tuned**.
  * Six account-number fields now report "not detected" instead of a read. Exact matches are unchanged (44/50), so these
    are fields the baseline read from the wrong (CTS-2010) position and got wrong anyway.
* **No unsafe approvals in either version:** 0 cheques approved with a wrong critical value, on every dataset. No
  cheque was approved at all in these runs. Every test cheque went to review, which is safe but not efficient. The
  reasons are mostly uncertain fields and words/figures disagreements.
  * Caveat: "today" was fixed at 2026-12-02 for reproducibility, so many synthetic cheques are stale (RL-01) by that
    date. That applies equally to both versions and does not affect the reading metrics.
* **Handwriting is the bottleneck everywhere:**
  * Synthetic figures: 51/120 exact. Words: 94/120.
  * Printouts: payee 1/13, figures 2/13, date 5/12.
  * IDRBT words: 4/45.
  * Printed fields are strong: synthetic IFSC 116/120, synthetic account 119/120, printout account 13/13.
* **Confident-but-wrong reads** (the dangerous kind): 2 synthetic amount-in-words, 2 synthetic IFSC, 1 synthetic account
  number; none on the printouts or IDRBT. None led to an approval: other fields or rules sent each of those cheques to review.
* **Regression scenarios (real app):** all 17 met their expectations, and none was approved.
  * Blur and 15° rotation → recapture.
  * Text page → format unknown → review.
  * Invalid date 31/04 → never normalised to a valid date.
  * Composited amount mismatch → review, never auto-rejected.
  * The upside-down CTS-2010 leaf is identified as CTS-2010: right family, orientation not handled. The pipeline still
    did not approve it.
* **Performance and system measurements:**
  * Single runs on one laptop GPU; not repeated, so ±10–20 % differences are within run-to-run variation.
  * Current: 5.2 s per synthetic cheque vs 3.9 s for the baseline, and 7.5 vs 8.2 s on IDRBT.
  * Peak GPU memory is the same in both versions (about 1.6 GB allocated).

## 7. Recommended next steps
1. **IDRBT figures template.** Re-derive the IDRBT fallback-profile `amount_figures` region from IDRBT **train**
   leaves (it is too narrow for Axis), then re-test once on the test split.
2. **Handwritten figures** are the weakest field on every dataset. Collect human-verified figure crops (annotation
   workflow, Phase 6) before considering any fine-tuning; evaluate on held-out writers only.
3. **Human ground truth for IDRBT.** Use `python -m dataio.annotate` to add dates, human boxes and verified IFSC/account
   values. Until then, IDRBT date accuracy and detection accuracy remain unevaluated.
4. **Orientation.** Detect 180°-rotated leaves before format identification (the upside-down case).
5. **The two Phase 6 candidate-detector errors** (words box missing trailing words; a truncated account number marked
   confident) remain open, and the candidate stays inactive.
6. **A larger test set.** IDRBT has 50 test cheques, 45 of them Axis; Canara/ICICI/Syndicate have 2/2/1. Per-bank
   conclusions for those three banks are not possible yet.
7. **Repeat timing runs** (3+) before drawing performance conclusions; record GPU clocks and temperature.
