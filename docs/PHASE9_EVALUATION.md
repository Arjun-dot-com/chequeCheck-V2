# Phase 9 — Evaluation and regression testing

Date: 2026-12-03. **No model, rule or frontend was changed to improve these numbers.** Phase 9 only adds evaluation
code, tests and reports.

## Deliverables

| Deliverable | Where |
|---|---|
| Accuracy report (baseline, current, change, per format, per field, failure cases, unavailable ground truth, next steps) | [reports/evaluation/REPORT.md](../reports/evaluation/REPORT.md) |
| Regression report (17 scenarios through the real app + manual override) | [reports/evaluation/REGRESSION.md](../reports/evaluation/REGRESSION.md) |
| User-attribution test report | [reports/evaluation/ATTRIBUTION.md](../reports/evaluation/ATTRIBUTION.md) |
| Performance report | [reports/evaluation/PERFORMANCE.md](../reports/evaluation/PERFORMANCE.md) |
| Per-format metrics (machine-readable) | `reports/evaluation/{metrics_baseline,metrics_current,format,detection,system}.json` |
| Evaluation scripts | `eval/p9_predict.py`, `eval/p9_eval.py`, `eval/p9_format.py`, `eval/p9_detection.py`, `eval/p9_system.py`, `eval/p9_report.py` |
| Automated tests | `tests/test_phase9_eval.py` (+ every earlier suite; full run in the status report) |

## How "baseline" and "current" are compared
* **Baseline** = commit `876aaa2`, the last commit before Phases 1–8. It is checked out as a separate git worktree with
  the same model weights linked in. **Current** = the working tree.
* `eval/p9_predict.py` runs whichever checkout it is pointed at over the **same 183 test images**
  (`reports/evaluation/manifest.json`):
  * CTS-2010 synthetic test — first 120, held-out fonts.
  * Printouts test — writer 2.
  * IDRBT v2 test — held-out writers.

  It adapts to what that version offers (the baseline has no format identifier). Ground truth is never visible to the
  pipeline: scoring happens afterwards in `eval/p9_eval.py`.
* Raw predictions (real IDRBT reads) stay in git-ignored `datasets/_eval/`. Reports show IDRBT failure cases by sample
  ID only, never their values.

## Reproduce
```
venv\Scripts\python -m eval.p9_eval manifest
git worktree add --detach <dir> 876aaa2        # then link models\detector, models\pretrained, models\signature, models\digits, data
venv\Scripts\python eval\p9_predict.py --code-root <dir> --manifest reports\evaluation\manifest.json --out datasets\_eval\p9_preds_baseline.json --label "baseline HEAD 876aaa2"
venv\Scripts\python eval\p9_predict.py --code-root .     --manifest reports\evaluation\manifest.json --out datasets\_eval\p9_preds_current.json  --label "current working tree"
venv\Scripts\python -m eval.p9_eval score --preds datasets\_eval\p9_preds_baseline.json --label baseline
venv\Scripts\python -m eval.p9_eval score --preds datasets\_eval\p9_preds_current.json  --label current
venv\Scripts\python -m eval.p9_eval format
venv\Scripts\python -m eval.p9_eval detection
venv\Scripts\python -m eval.p9_system
venv\Scripts\python -m pytest tests\test_phase8_identity.py tests\test_phase9_eval.py tests\test_audit_chain.py --junitxml=reports\evaluation\attribution_junit.xml
venv\Scripts\python -m eval.p9_report
```
GPU jobs must run one after another (6 GB GPU). Total time is about 1 hour 15 minutes.

## Harness bugs found and fixed during this phase (not application bugs)
* The prediction script changed into the checkout under test before writing its output, so the first baseline run's
  results were written to the wrong place and lost. Output paths are now resolved first, and the run was repeated.
* Two attribution checks initially read FAIL because of the harness itself:
  * A Receiver trying to check was expected to get 409; the app correctly answered 403, because a Receiver has no
    check permission. The check now uses a Bank Admin, who holds both permissions, to prove maker ≠ checker (409).
  * The lifecycle snapshot was taken before two report exports, so the after-restart comparison saw extra (genuine) stages.

  After the fixes all 13 real-pipeline attribution checks pass, along with the 19 automated attribution tests. No
  application code changed.
