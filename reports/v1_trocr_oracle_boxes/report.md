# Evaluation report — v1_trocr_oracle_boxes

- pipeline(s): v1-trocr-oracle-boxes
- eval config: `eval-1.1.0`; GT: data\synth\v1\test\gt.jsonl
- predictions: 500

> Groups are reported separately and **never averaged together**. `coverage` = share of fields the pipeline marked *confident*; `silent error` = critical field marked confident but wrong (share of all GT items). Missing predictions count as `not_detected` (and as wrong for exact match).

## Group: synthetic

- cheques: 500 (missing predictions: 0)
- cheques with ≥1 silent critical error: 63.6%

| field | n | detected | exact | CER | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bank_block | 500 | 100.0% | 0.0% | 0.700 | 100.0% | 0.0% | n/a | n/a |
| ifsc | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| account_number | 500 | 100.0% | 79.8% | 0.018 | 100.0% | 79.8% | 20.2% | n/a |
| payee | 500 | 100.0% | 68.8% | 0.040 | 100.0% | 68.8% | 31.2% | n/a |
| amount_words | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |
| amount_figures | 500 | 100.0% | 4.6% | 0.403 | 100.0% | 4.6% | n/a | n/a |
| date | 500 | 100.0% | 9.6% | 0.484 | 100.0% | 9.6% | n/a | n/a |
| micr_line | 500 | 0.0% | 0.0% | 1.000 | 0.0% | n/a | n/a | n/a |

Normalised values (exact match only):

| value | n | detected | exact | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_paise@amount_words | 500 | 0.0% | 0.0% | 0.0% | n/a | 0.0% | n/a |
| amount_paise@amount_figures | 500 | 38.8% | 9.4% | 38.8% | 24.2% | 29.4% | n/a |
| date_iso | 500 | 13.4% | 9.6% | 13.4% | 71.6% | 3.8% | n/a |
| cheque_number | 500 | 0.0% | 0.0% | 0.0% | n/a | 0.0% | n/a |

Handwritten exact match by GT font:

- **payee**: Cedarville Cursive 71.5%, La Belle Aurore 74.5%, Reenie Beanie 61.0%
- **amount_words**: Cedarville Cursive 0.0%, La Belle Aurore 0.0%, Reenie Beanie 0.0%
- **amount_figures**: Cedarville Cursive 2.3%, La Belle Aurore 7.3%, Reenie Beanie 4.6%
- **date**: Cedarville Cursive 11.1%, La Belle Aurore 16.8%, Reenie Beanie 1.8%

## Group: public

_No ground truth in this group for this run._

## Group: printout

_No ground truth in this group for this run._

## Notes

- DIAGNOSTIC: GT boxes replaced V1 YOLO (oracle). This is NOT an achievable pipeline result; it isolates V1 TrOCR quality.
- V1 run on 500 images from data\synth\v1\test\gt.jsonl
- state policy: as_reported (V1 shows every OCR output with confidence 100.0; that constant is NOT used as a confidence)
- V1 has no ifsc / amount_words / micr_line outputs -> not_detected. V1 ChqNo crop scored as normalised cheque_number.
- device: cuda; YOLO weights sha256 d60c294ed3ded6ea5642eaccfebb203be06decf47438c8eea967e37d7830eca6
