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
| date_iso | 0.0% → **93.4%** | n/a → **98.3%** | 0.0% → **1.6%** |
| cheque_number | 70.8% → **70.8%** | 100.0% → **100.0%** | 0.0% → **0.0%** |

Cheques with ≥1 silent critical error: 1.8% → **3.4%**

| mode | automation rate (before → after) | automated n | wrong automatic decisions (before → after) | decisions after |
|---|---|---|---|---|
| presenting | 0.0% → **1.6%** | 0 → 8 | 0 → **0** | {'NEEDS_REVIEW': 492, 'APPROVED': 8} |
| paying | 0.0% → **2.8%** | 0 → 14 | 0 → **0** | {'NEEDS_REVIEW': 486, 'REJECTED': 14} |

Rules: rules-1.1.0 → n/a. Evaluation clock: each cheque presented on its GT date + 10 days. Latency mean 2721.8 ms (p95 5026.3), VRAM peak 1729.1 MB.
