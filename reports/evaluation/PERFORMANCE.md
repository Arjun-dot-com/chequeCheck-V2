# Phase 9 — Performance report

Hardware: NVIDIA GeForce RTX 4050 Laptop GPU; process memory sampled every 0.2 s.

## Batch runs over the test manifest (direct pipeline calls)

| | baseline | current |
|---|---|---|
| model load (s) | 23.1 | 30.65 |
| peak GPU allocated (MB) | 1613.5 | 1613.5 |
| peak GPU reserved (MB) | 2156.0 | 2134.0 |
| peak process RAM (MB) | 2113.8 | 2027.3 |
| s/cheque cts2010_synthetic (mean / p95) | 3.9 / 5.89 | 5.17 / 7.62 |
| failures cts2010_synthetic | 0/120 | 0/120 |
| s/cheque cts2010_printout (mean / p95) | 3.96 / 4.44 | 4.31 / 4.9 |
| failures cts2010_printout | 0/13 | 0/13 |
| s/cheque idrbt (mean / p95) | 8.19 / 14.75 | 7.5 / 11.65 |
| failures idrbt | 0/50 | 0/50 |

## Real application (current), eval/p9_system.py

* Component loading (all models via `Components.load`): **23.9 s**; GPU allocated after load 1360.0 MB; peak during processing 1559.6 MB; peak process RAM 2193.0 MB.
* Upload → decision: median 5.8 s, p95 10.5 s (n = 17).
* Processing failures: 0/17.

| API call | n | median (ms) | p95 (ms) | max (ms) |
|---|---|---|---|---|
| POST /cheques | 17 | 67.4 | 172.9 | 189.1 |
| GET /cheques/{id} | 17 | 10.9 | 18.7 | 19.3 |
| GET /cheques/{id}/activity | 17 | 6.7 | 11.7 | 11.9 |
| POST /cheques/{id}/format | 1 | 4391.5 | 4391.5 | 4391.5 |
| GET /cheques/{id}/report.pdf | 1 | 228.5 | 228.5 | 228.5 |
| GET /users | 1 | 10.3 | 10.3 | 10.3 |
| GET /activity | 1 | 14.6 | 14.6 | 14.6 |

API timings are in-process (FastAPI TestClient): they exclude network transfer. `POST /cheques` returns after the file is stored; processing is asynchronous on a single GPU worker.
