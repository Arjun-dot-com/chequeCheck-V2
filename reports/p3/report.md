# Evaluation report — p3_readers

- pipeline(s): v2-p3
- eval config: `eval-1.1.0`; GT: data\synth\v1\test\gt.jsonl
- predictions: 500

> Groups are reported separately and **never averaged together**. `coverage` = share of fields the pipeline marked *confident*; `silent error` = critical field marked confident but wrong (share of all GT items). Missing predictions count as `not_detected` (and as wrong for exact match).

## Group: synthetic

- cheques: 500 (missing predictions: 0)
- cheques with ≥1 silent critical error: 1.8%

| field | n | detected | exact | CER | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bank_block | 500 | 100.0% | 42.4% | 0.023 | 0.0% | n/a | n/a | 0.503 |
| ifsc | 500 | 100.0% | 95.0% | 0.005 | 88.8% | 97.5% | n/a | 0.022 |
| account_number | 500 | 100.0% | 99.4% | 0.000 | 99.6% | 99.4% | 0.6% | 0.026 |
| payee | 500 | 100.0% | 65.4% | 0.052 | 10.8% | 100.0% | 0.0% | 0.217 |
| amount_words | 500 | 100.0% | 23.8% | 0.220 | 61.8% | 38.5% | n/a | 0.389 |
| amount_figures | 500 | 100.0% | 6.8% | 0.315 | 0.0% | n/a | n/a | 0.656 |
| date | 500 | 100.0% | 37.2% | 0.196 | 0.0% | n/a | n/a | 0.315 |
| micr_line | 500 | 100.0% | 69.8% | 0.063 | 70.8% | 97.5% | n/a | 0.220 |

Normalised values (exact match only):

| value | n | detected | exact | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_paise@amount_words | 500 | 61.8% | 60.6% | 61.8% | 98.1% | 1.2% | 0.210 |
| amount_paise@amount_figures | 500 | 81.0% | 22.4% | 0.0% | n/a | 0.0% | 0.467 |
| date_iso | 500 | 90.0% | 37.4% | 0.0% | n/a | 0.0% | 0.313 |
| cheque_number | 500 | 76.6% | 76.2% | 70.8% | 100.0% | 0.0% | 0.278 |

Handwritten exact match by GT font:

- **payee**: Cedarville Cursive 72.1%, La Belle Aurore 63.8%, Reenie Beanie 59.9%
- **amount_words**: Cedarville Cursive 19.6%, La Belle Aurore 20.1%, Reenie Beanie 30.9%
- **amount_figures**: Cedarville Cursive 2.8%, La Belle Aurore 8.6%, Reenie Beanie 9.2%
- **date**: Cedarville Cursive 46.1%, La Belle Aurore 45.6%, Reenie Beanie 20.5%

## Group: public

_No ground truth in this group for this run._

## Group: printout

_No ground truth in this group for this run._

## Notes

- V2 P3: trained field detector + field readers; thresholds calibrated on synthetic VAL (synthetic_only)
- synthetic test split uses held-out handwriting fonts
