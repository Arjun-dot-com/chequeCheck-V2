# Evaluation report — printout

- pipeline(s): v2-final
- eval config: `eval-1.2.0`; GT: data\printout\gt.jsonl
- predictions: 28

> Groups are reported separately and **never averaged together**. `coverage` = share of fields the pipeline marked *confident*; `silent error` = critical field marked confident but wrong (share of all GT items). Missing predictions count as `not_detected` (and as wrong for exact match).

## Group: synthetic

- capture conditions: rendered synthetic images (config/synth.yaml); handwriting fonts held out per split
- date plausibility window while reading: **on** (reference: eval_clock)

_No ground truth in this group for this run._

## Group: public

- date plausibility window while reading: **on** (reference: today)

_No ground truth in this group for this run._

## Group: printout

- capture conditions: Adobe Scan for Android, auto-crop + enhancement, ~130–170 DPI, few writers
- date plausibility window while reading: **off**

- cheques: 28 (missing predictions: 0)
- cheques with ≥1 silent critical error: 0.0%

| field | n | detected | exact | CER | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bank_block | 28 | 100.0% | 3.6% | 1.779 | 0.0% | n/a | n/a | 0.807 |
| ifsc | 28 | 100.0% | 50.0% | 0.149 | 46.4% | 84.6% | n/a | 0.313 |
| account_number | 28 | 100.0% | 100.0% | 0.000 | 100.0% | 100.0% | 0.0% | 0.058 |
| payee | 28 | 100.0% | 17.9% | 0.393 | 0.0% | n/a | 0.0% | 0.486 |
| amount_words | 28 | 100.0% | 14.3% | 0.381 | 25.0% | 28.6% | n/a | 0.484 |
| amount_figures | 28 | 100.0% | 3.6% | 0.486 | 10.7% | 0.0% | n/a | 0.541 |
| date | 28 | 100.0% | 32.1% | 0.286 | 0.0% | n/a | n/a | 0.287 |
| micr_line | 28 | 100.0% | 14.3% | 0.454 | 14.3% | 100.0% | n/a | 0.331 |

Normalised values (exact match only):

| value | n | detected | exact | coverage | acc@confident | silent err | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_paise@amount_words | 28 | 46.4% | 42.9% | 25.0% | 100.0% | 0.0% | 0.352 |
| amount_paise@amount_figures | 28 | 85.7% | 25.0% | 10.7% | 100.0% | 0.0% | 0.398 |
| date_iso | 27 | 77.8% | 33.3% | 0.0% | n/a | 0.0% | 0.287 |
| cheque_number | 28 | 17.9% | 17.9% | 14.3% | 100.0% | 0.0% | 0.531 |

## Notes

- printout group only - never averaged with synthetic
