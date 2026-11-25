# Comparison: p3_readers vs v1_baseline

- base: v1-baseline (500 predictions)
- new: v2-p3 (500 predictions)

> Per evaluation group; groups are never averaged. *silent err* = critical field marked confident but wrong (share of all GT items) — the number that matters most for a validator. Exact match of normalised values is shown separately below.

## Group: synthetic

Cheques: base 500, new 500. Cheques with ≥1 silent critical error: base 0.0%, new **1.8%**.

| field | exact (base → new) | CER (base → new) | coverage (base → new) | acc@confident (base → new) | silent err (base → new) |
|---|---|---|---|---|---|
| bank_block | 0.0% → 42.4% | 1.000 → 0.023 | 0.0% → 0.0% | n/a → n/a | n/a → **n/a** |
| ifsc | 0.0% → 95.0% | 1.000 → 0.005 | 0.0% → 88.8% | n/a → 97.5% | n/a → **n/a** |
| account_number | 0.0% → 99.4% | 1.000 → 0.000 | 0.0% → 99.6% | n/a → 99.4% | 0.0% → **0.6%** |
| payee | 0.0% → 65.4% | 1.000 → 0.052 | 0.0% → 10.8% | n/a → 100.0% | 0.0% → **0.0%** |
| amount_words | 0.0% → 23.8% | 1.000 → 0.220 | 0.0% → 61.8% | n/a → 38.5% | n/a → **n/a** |
| amount_figures | 0.0% → 6.8% | 1.000 → 0.315 | 0.0% → 0.0% | n/a → n/a | n/a → **n/a** |
| date | 0.0% → 37.2% | 1.000 → 0.196 | 0.0% → 0.0% | n/a → n/a | n/a → **n/a** |
| micr_line | 0.0% → 69.8% | 1.000 → 0.063 | 0.0% → 70.8% | n/a → 97.5% | n/a → **n/a** |

| normalised value | exact (base → new) | coverage (base → new) | acc@confident (base → new) | silent err (base → new) | ECE new |
|---|---|---|---|---|---|
| amount_paise@amount_words | 0.0% → 60.6% | 0.0% → 61.8% | n/a → 98.1% | 0.0% → **1.2%** | 0.210 |
| amount_paise@amount_figures | 0.0% → 22.4% | 0.0% → 0.0% | n/a → n/a | 0.0% → **0.0%** | 0.467 |
| date_iso | 0.0% → 37.4% | 0.0% → 0.0% | n/a → n/a | 0.0% → **0.0%** | 0.313 |
| cheque_number | 0.0% → 76.2% | 0.0% → 70.8% | n/a → 100.0% | 0.0% → **0.0%** | 0.278 |

## Performance (new)

- per-cheque latency: mean 5385.2 ms, p50 5879.3 ms, p95 8606.7 ms, max 11360.6 ms (n=500)
- stage means (ms): {'preprocess': 343.5, 'detect': 118.8, 'handwriting': 2603.9, 'printed': 2068.4, 'micr': 228.2, 'total': 5362.8}
- VRAM peak (torch allocated): max 1713.7 MB, mean 1633.0 MB — torch.cuda.max_memory_allocated per cheque (readers + detector, excludes CUDA context)
