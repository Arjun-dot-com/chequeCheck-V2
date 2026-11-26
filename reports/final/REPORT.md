# ChequeCheck V2 — final evaluation

All numbers are on **synthetic** data unless stated. Evaluation groups are reported separately and never averaged.

## Sample sizes

- synthetic test split (held-out handwriting fonts): **n = 500 cheques**
- printout (real handwriting on printed templates): **n = 28** — separate report: [`reports/printout/REPORT.md`](../printout/REPORT.md) (capture: Adobe Scan for Android, auto-crop + enhancement, ~130–170 DPI, few writers; date window while reading: off)
- public real cheques: n = 0 (no labelled set)
- signature verifier: CEDAR test signers = 11 writers, 1760 pairs

## Fields — V1 vs V2 (synthetic test)

Cheques with ≥1 *silent* critical error (critical field marked confident but wrong): V1 0.0% (V1 detected nothing) · V1 recogniser on perfect boxes 63.6% · **V2 1.8%**

| value | V1 exact | V2 exact | V2 coverage (confident) | V2 accuracy when confident | V2 silent error |
|---|---|---|---|---|---|
| amount_paise@amount_words | 0.0% | 60.6% | 61.8% | 98.1% | 1.2% |
| amount_paise@amount_figures | 0.0% | 30.4% | 20.6% | 100.0% | 0.0% |
| date_iso | 0.0% | 96.4% | 0.0% | n/a | 0.0% |
| cheque_number | 0.0% | 76.2% | 70.8% | 100.0% | 0.0% |
| payee (text) | 0.0% | 65.4% | 10.8% | 100.0% | 0.0% |
| account_number (text) | 0.0% | 99.4% | 97.6% | 99.4% | 0.6% |
| ifsc (text) | 0.0% | 95.0% | 88.8% | 97.5% | n/a |
| micr_line (text) | 0.0% | 69.8% | 70.8% | 97.5% | n/a |

## Decisions (synthetic test, V2)

Evaluation clock: each cheque presented on its GT date + 10 days. *Automated* = APPROVED / REJECTED / ON_HOLD / RECAPTURE without a human. *Silent decision error* = automated decision that differs from the oracle decision (same rules on the ground-truth values).

| mode | automation rate | automated (n) | silent decision errors | system decisions | oracle decisions |
|---|---|---|---|---|---|
| presenting | 0.0% | 0 | 0 (n/a of automated) | {'NEEDS_REVIEW': 500} | {'APPROVED': 500} |
| paying | 2.8% | 14 | 0 (0.0% of automated) | {'NEEDS_REVIEW': 486, 'REJECTED': 14} | {'NEEDS_REVIEW': 300, 'APPROVED': 45, 'REJECTED': 155} |

SG-01 outcomes (paying mode): {'fail_unverified': 393, 'pass': 75, 'fail_verified': 29, 'not_checked': 3}.

## Performance

- per-cheque latency (extraction + rules, both modes): p50 2204.3 ms, p95 3115.5 ms (RTX 4050 laptop, 6 GB; the mean is not shown — a long run can span a system sleep)
- VRAM peak (torch allocated, all models loaded): 1729.1 MB

## Field detector

- field_detector:det_20261125_145801_yolov8s: synthetic test (held-out fonts) mAP50 **0.995**, mAP50-95 **0.9382**

## Signature verifier (public data, writer-independent)

- signature_verifier:sig_20261125_192107_cedar: CEDAR test signers — **EER 0.2182**, ROC AUC 0.8502
- thresholds (chosen on validation signers): t_low 0.04171 (test FAR 0.0011, FRR 0.9864), t_high 1.38692 (test FAR 0.6568, FRR 0.0261)
- genuine pairs falling in the uncertain band: 96.0% — the verifier is weak; most cheques go to review

## Honest limits

- Real handwriting: only the printout group (n = 28, few writers, phone scans) — amount from words confident 21.4%, amount from figures confident 0.0%, payee confident 0.0%; automation 0.0%. Every other accuracy number above is synthetic.
- Amount in figures is marked confident only by cross-field corroboration with a confident amount in words (20.6% of synthetic test cheques, 100.0% accurate when confident); on its own the figures reader never reaches the 99% threshold.
- Dates are always reviewed: the date threshold is null (confident share 0.0%). A val-calibrated threshold for the digit CNN was tried and reverted because it added silent date errors on the synthetic test split.
- Every words/figures mismatch goes to review (EX-01 policy), never to an automatic rejection.
- Automation on the synthetic test split: presenting 0.0% (0 cheques), paying 2.8% (14 cheques: {'NEEDS_REVIEW': 486, 'REJECTED': 14}); wrong automatic decisions 0 / 0. The oracle columns show what perfect readers would allow.
- Thresholds are calibrated on synthetic data only (`synthetic_only`); signature thresholds on CEDAR only.
- The demo set found a confident misread the synthetic data never exposed (repeated digits in account numbers); a guard now caps such reads at uncertain.
- Synthetic latency and decisions use the evaluation clock described above (GT date + 10 days), not the real calendar.
