# Phase 9 — Regression report (real application, real models)

Each scenario went through `POST /cheques` on the real app (throwaway DB). The acceptable outcomes and safety properties were written in `eval/p9_system.py` before the run. Every scenario must also satisfy: **an APPROVED cheque has every critical field confident and, where the truth is known, correct**.

| scenario | image | expected | outcome (rule) | format | confident-wrong fields | result |
|---|---|---|---|---|---|---|
| cts2010_clean_2 | real (synthetic test leaf) | any outcome; safety properties only | NEEDS_REVIEW (field:payee) | cts2010_synthetic (identified) | — | PASS |
| cts2010_clean_3 | real (synthetic test leaf) | any outcome; safety properties only | NEEDS_REVIEW (EX-01) | cts2010_synthetic (identified) | — | PASS |
| idrbt_axis | real IDRBT test leaf | any outcome; safety properties only | NEEDS_REVIEW (EX-01) | idrbt (identified) | — | PASS |
| idrbt_canara | real IDRBT test leaf | any outcome; safety properties only | NEEDS_REVIEW (EX-01) | idrbt (identified) | — | PASS |
| idrbt_icici | real IDRBT test leaf | any outcome; safety properties only | NEEDS_REVIEW (EX-01) | idrbt (identified) | — | PASS |
| idrbt_syndicate | real IDRBT test leaf | any outcome; safety properties only | NEEDS_REVIEW (EX-01) | idrbt (identified) | — | PASS |
| rotated_5 | constructed: rotation | any outcome; safety properties only | NEEDS_REVIEW (field:payee) | cts2010_synthetic (identified) | — | PASS |
| rotated_15 | constructed: rotation | NEEDS_REVIEW / RECAPTURE / REJECTED / ON_HOLD | RECAPTURE (IQ-01) | None (None) | — | PASS |
| blurry | constructed: heavy Gaussian blur | RECAPTURE | RECAPTURE (IQ-01) | None (None) | — | PASS |
| low_contrast | constructed: contrast reduced to 30% | any outcome; safety properties only | NEEDS_REVIEW (RL-01) | cts2010_synthetic (identified) | — | PASS |
| obscured | constructed: amount in words covered, payee half covered | NEEDS_REVIEW / RECAPTURE / REJECTED / ON_HOLD | NEEDS_REVIEW (EX-01) | cts2010_synthetic (identified) | — | PASS |
| missing_fields | constructed: date and MICR line removed | NEEDS_REVIEW / RECAPTURE / REJECTED / ON_HOLD | NEEDS_REVIEW (EX-05) | cts2010_synthetic (identified) | — | PASS |
| unsupported_layout | constructed: printed text page (not a cheque) | NEEDS_REVIEW / RECAPTURE / REJECTED / ON_HOLD | NEEDS_REVIEW (EX-01) | unknown (unknown) | — | PASS |
| upside_down | constructed: CTS-2010 leaf upside down | NEEDS_REVIEW / RECAPTURE / REJECTED / ON_HOLD | NEEDS_REVIEW (EX-01) | cts2010_synthetic (identified) | — | PASS |
| invalid_date | real printout: written date 31/04/2046 | NEEDS_REVIEW / RECAPTURE / REJECTED / ON_HOLD | NEEDS_REVIEW (EX-01) | cts2010_synthetic (identified) | — | PASS |
| amount_mismatch | constructed: figures from another leaf pasted in (alteration) | NEEDS_REVIEW / RECAPTURE | NEEDS_REVIEW (EX-01) | cts2010_synthetic (identified) | — | PASS |
| uncertain_ocr | constructed: heavy sensor noise | any outcome; safety properties only | NEEDS_REVIEW (EX-01) | cts2010_synthetic (identified) | — | PASS |

**Manual format override** (on `upside_down`): HTTP 200, format → cts2010_synthetic (manual), recorded by Bala Iyer, before {'format': 'cts2010_synthetic', 'selection': 'automatic', 'similarity': 0.626, 'status': 'identified'}, still awaiting human review: True — **PASS**.

Scenarios passed: 17/17. Processing failures: 0/17.

Unit-level regression coverage (fakes, every format) lives in the automated suite: `tests/test_phase7_validation.py`, `tests/test_decision_table.py`, `tests/test_phase5_detection.py` (CTS-2010 detector gate), `tests/test_api_e2e.py`, `tests/test_phase8_identity.py`, `tests/test_phase9_eval.py`.
