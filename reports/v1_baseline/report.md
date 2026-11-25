# Evaluation report — v1_baseline

- pipeline(s): v1-baseline
- eval config: `eval-1.1.0`; GT: data\synth\v1\test\gt.jsonl
- predictions: 500

> Groups are reported separately and **never averaged together**. `coverage` = share of fields the pipeline marked *confident*; `silent error` = critical field marked confident but wrong (share of all GT items). Missing predictions count as `not_detected` (and as wrong for exact match).

## Group: synthetic

- cheques: 500 (missing predictions: 0)
- cheques with ≥1 silent critical error: 0.0%

| field | n | detected | exact | CER | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bank_block | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| ifsc | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| account_number | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | 0.0% | n/a |
| payee | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | 0.0% | n/a |
| amount_words | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| amount_figures | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| date | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| micr_line | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |

Normalised values (exact match only):

| value | n | detected | exact | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_paise@amount_words | 500 | 0.0% | 0.0% | 0.0% | n/a | 0.0% | n/a |
| amount_paise@amount_figures | 500 | 0.0% | 0.0% | 0.0% | n/a | 0.0% | n/a |
| date_iso | 500 | 0.0% | 0.0% | 0.0% | n/a | 0.0% | n/a |
| cheque_number | 500 | 0.0% | 0.0% | 0.0% | n/a | 0.0% | n/a |

Handwritten exact match by GT font:

- **payee**: Cedarville Cursive 0.0%, La Belle Aurore 0.0%, Reenie Beanie 0.0%
- **amount_words**: Cedarville Cursive 0.0%, La Belle Aurore 0.0%, Reenie Beanie 0.0%
- **amount_figures**: Cedarville Cursive 0.0%, La Belle Aurore 0.0%, Reenie Beanie 0.0%
- **date**: Cedarville Cursive 0.0%, La Belle Aurore 0.0%, Reenie Beanie 0.0%

## Group: public

_No ground truth in this group for this run._

## Group: printout

_No ground truth in this group for this run._

## Notes

- Faithful V1: V1 YOLO detector + V1 TrOCR. V1 YOLO (stopped at epoch 11/50, mAP50 0.03) detected no field on any test image.
- state policy: as_reported (V1 shows every OCR output with confidence 100.0; that constant is NOT used as a confidence)
