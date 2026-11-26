# Fix sprint — before / after (synthetic test)

Synthetic test split, n = 500 cheques (held-out handwriting fonts). Never averaged with other groups.

| field | confident share (before → after) | accuracy when confident (before → after) | silent error (before → after) |
|---|---|---|---|
| payee | 10.8% → **10.8%** | 100.0% → **100.0%** | 0.0% → **0.0%** |
| account_number | 97.6% → **97.6%** | 99.4% → **99.4%** | 0.6% → **0.6%** |
| ifsc | 88.8% → **88.8%** | 97.5% → **97.5%** | n/a → **n/a** |
| micr_line | 70.8% → **70.8%** | 97.5% → **97.5%** | n/a → **n/a** |
| amount_paise@amount_words | 61.8% → **61.8%** | 98.1% → **98.1%** | 1.2% → **1.2%** |
| amount_paise@amount_figures | 0.0% → **20.6%** | n/a → **100.0%** | 0.0% → **0.0%** |
| date_iso | 0.0% → **0.0%** | n/a → **n/a** | 0.0% → **0.0%** |
| cheque_number | 70.8% → **70.8%** | 100.0% → **100.0%** | 0.0% → **0.0%** |

Cheques with ≥1 silent critical error: 1.8% → **1.8%**

| mode | automation rate (before → after) | automated n | wrong automatic decisions (before → after) | decisions after |
|---|---|---|---|---|
| presenting | 0.0% → **0.0%** | 0 → 0 | 0 → **0** | {'NEEDS_REVIEW': 500} |
| paying | 0.0% → **2.8%** | 0 → 14 | 0 → **0** | {'NEEDS_REVIEW': 486, 'REJECTED': 14} |

Rules: rules-1.1.0 → rules-1.2.0 (config at report time). Evaluation clock: each cheque presented on its GT date + 10 days. Latency mean 57352.4 ms (p95 3115.5), VRAM peak 1729.1 MB.

## Reverted in this sprint (attempt 1)

The first after-run used the val-calibrated date threshold (0.100452) with the new digit CNN:
date confident 93.4% at 98.3% accuracy-when-confident, **silent date errors 0% → 1.6%**, cheques with a silent
critical error **1.8% → 3.4%**, automation presenting 1.6% / paying 2.8%, wrong automatic decisions 0 / 0.
Because silent errors rose, the date threshold was set back to null (thresholds-1.1.1) and the evaluation re-run;
the table above is the re-run. Attempt-1 files: `reports/final/attempt1_date_threshold/`.

Latency note: the re-run's *mean* (57 s) is contaminated by the laptop sleeping during the overnight run (wall
clock 00:29 → 08:27); p50 2.2 s / p95 3.1 s are representative.
