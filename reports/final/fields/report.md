# Evaluation report — v2_final

- pipeline(s): v2-final
- eval config: `eval-1.2.0`; GT: C:\Users\arjun\Desktop\pyTutirial\OPENCV\chequeCheckV2\data\synth\v1\test\gt.jsonl
- predictions: 500

> Groups are reported separately and **never averaged together**. `coverage` = share of fields the pipeline marked *confident*; `silent error` = critical field marked confident but wrong (share of all GT items). Missing predictions count as `not_detected` (and as wrong for exact match).

## Group: synthetic

- capture conditions: rendered synthetic images (config/synth.yaml); handwriting fonts held out per split
- date plausibility window while reading: **on** (reference: eval_clock)

- cheques: 500 (missing predictions: 0)
- cheques with ≥1 silent critical error: 1.8%

| field | n | detected | exact | CER | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bank_block | 500 | 100.0% | 42.4% | 0.023 | 0.0% | n/a | n/a | 0.503 |
| ifsc | 500 | 100.0% | 95.0% | 0.005 | 88.8% | 97.5% | n/a | 0.022 |
| account_number | 500 | 100.0% | 99.4% | 0.000 | 97.6% | 99.4% | 0.6% | 0.026 |
| payee | 500 | 100.0% | 65.4% | 0.052 | 10.8% | 100.0% | 0.0% | 0.217 |
| amount_words | 500 | 100.0% | 23.8% | 0.220 | 61.8% | 38.5% | n/a | 0.389 |
| amount_figures | 500 | 100.0% | 8.8% | 0.306 | 20.6% | 25.2% | n/a | 0.683 |
| date | 500 | 100.0% | 96.4% | 0.011 | 0.0% | n/a | n/a | 0.387 |
| micr_line | 500 | 100.0% | 69.8% | 0.063 | 70.8% | 97.5% | n/a | 0.220 |

Normalised values (exact match only):

| value | n | detected | exact | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_paise@amount_words | 500 | 61.8% | 60.6% | 61.8% | 98.1% | 1.2% | 0.210 |
| amount_paise@amount_figures | 500 | 81.0% | 30.4% | 20.6% | 100.0% | 0.0% | 0.580 |
| date_iso | 500 | 99.4% | 96.4% | 0.0% | n/a | 0.0% | 0.387 |
| cheque_number | 500 | 76.6% | 76.2% | 70.8% | 100.0% | 0.0% | 0.278 |

Handwritten exact match by GT font:

- **payee**: Cedarville Cursive 72.1%, La Belle Aurore 63.8%, Reenie Beanie 59.9%
- **amount_words**: Cedarville Cursive 19.6%, La Belle Aurore 20.1%, Reenie Beanie 30.9%
- **amount_figures**: Cedarville Cursive 5.1%, La Belle Aurore 10.6%, Reenie Beanie 11.0%
- **date**: Cedarville Cursive 98.9%, La Belle Aurore 98.7%, Reenie Beanie 91.8%

## Group: public

- date plausibility window while reading: **on** (reference: today)

_No ground truth in this group for this run._

## Group: printout

- capture conditions: Adobe Scan for Android, auto-crop + enhancement, ~130–170 DPI, few writers
- date plausibility window while reading: **off**

_No ground truth in this group for this run._

## Notes

- V2 final pipeline (trained detector + field readers + synthetic_only thresholds)
