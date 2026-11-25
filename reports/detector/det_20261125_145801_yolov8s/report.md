# Field detector evaluation — det_20261125_145801_yolov8s

Split: **synthetic test** (handwriting fonts held out from train/val). Synthetic-only result: it does not show performance on real cheques (see the printout/public contact sheets).

- overall mAP50 **0.995**, mAP50-95 **0.938**, P 0.999, R 0.999

| class | precision | recall | mAP50 | mAP50-95 |
|---|---:|---:|---:|---:|
| bank_block | 0.999 | 1.000 | 0.995 | 0.991 |
| ifsc | 0.999 | 1.000 | 0.995 | 0.935 |
| account_number | 0.999 | 1.000 | 0.995 | 0.939 |
| payee | 0.999 | 1.000 | 0.995 | 0.909 |
| amount_words | 1.000 | 0.994 | 0.995 | 0.909 |
| amount_figures | 0.999 | 1.000 | 0.995 | 0.924 |
| date | 0.999 | 1.000 | 0.995 | 0.995 |
| signature | 0.998 | 1.000 | 0.995 | 0.928 |
| micr_line | 1.000 | 1.000 | 0.995 | 0.914 |
