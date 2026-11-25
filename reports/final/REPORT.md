# ChequeCheck V2 — final evaluation

All numbers are on **synthetic** data unless stated. Evaluation groups are reported separately and never averaged.

## Sample sizes

- synthetic test split (held-out handwriting fonts): **n = 500 cheques**
- printout (real handwriting on printed templates): **n = 0** — not photographed yet, so no real-handwriting result exists
- public real cheques: n = 0 (no labelled set)
- signature verifier: CEDAR test signers = 11 writers, 1760 pairs

## Fields — V1 vs V2 (synthetic test)

Cheques with ≥1 *silent* critical error (critical field marked confident but wrong): V1 0.0% (V1 detected nothing) · V1 recogniser on perfect boxes 63.6% · **V2 1.8%**

| value | V1 exact | V2 exact | V2 coverage (confident) | V2 accuracy when confident | V2 silent error |
|---|---|---|---|---|---|
| amount_paise@amount_words | 0.0% | 60.6% | 61.8% | 98.1% | 1.2% |
| amount_paise@amount_figures | 0.0% | 22.4% | 0.0% | n/a | 0.0% |
| date_iso | 0.0% | 37.4% | 0.0% | n/a | 0.0% |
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
| paying | 0.0% | 0 | 0 (n/a of automated) | {'NEEDS_REVIEW': 500} | {'NEEDS_REVIEW': 300, 'APPROVED': 45, 'REJECTED': 155} |

Rules version rules-1.1.0 (decisions recomputed from persisted extraction after a rules change (no re-extraction)). With the previous rules-1.0.0, paying mode automated 19 cheques (3.8%, all REJECTED) of which **2 were wrong (10.5%)**: one verified 'leaf not issued' caused by a misread account number that the bank did not know, one verified 'insufficient funds' resting on a confidently misread amount-in-words while the figures read was uncertain. rules-1.1.0 makes both cases unverifiable (review), which removes the silent decision errors and — because amount-in-figures is never confident — also removes all automation for now.

SG-01 outcomes (paying mode): {'fail_unverified': 393, 'pass': 75, 'fail_verified': 29, 'not_checked': 3}.

## Performance

- per-cheque latency (extraction + rules, both modes): mean 3300.2 ms, p50 2869.8 ms, p95 6316.2 ms (RTX 4050 laptop, 6 GB)
- VRAM peak (torch allocated, all models loaded): 1729.1 MB

## Field detector

- field_detector:det_20261125_145801_yolov8s: synthetic test (held-out fonts) mAP50 **0.995**, mAP50-95 **0.9382**

## Signature verifier (public data, writer-independent)

- signature_verifier:sig_20261125_192107_cedar: CEDAR test signers — **EER 0.2182**, ROC AUC 0.8502
- thresholds (chosen on validation signers): t_low 0.04171 (test FAR 0.0011, FRR 0.9864), t_high 1.38692 (test FAR 0.6568, FRR 0.0261)
- genuine pairs falling in the uncertain band: 96.0% — the verifier is weak; most cheques go to review

## Honest limits

- No real-cheque or real-handwriting evaluation yet (printout n = 0). Every accuracy number above is synthetic.
- Amount-in-figures and date are never marked confident (no threshold reached 99% on synthetic validation), so nearly every cheque needs a human: the automation rate is low by design until those readers improve (e.g. fine-tuned TrOCR).
- Thresholds are calibrated on synthetic data only (`synthetic_only`); signature thresholds on CEDAR only.
- The demo set found a confident misread the synthetic data never exposed (repeated zeros in account numbers); a guard now caps such reads at uncertain.
- Automation is 0% on the synthetic test set: every cheque currently goes to a human reviewer. The oracle column shows what perfect readers would allow (presenting: all APPROVED; paying: 45 APPROVED / 155 REJECTED / 300 review, the latter mostly because the signature verifier is in its uncertain band).
- Latency and decisions were measured with the evaluation clock described above, not the real calendar.
