# Phase 3 evaluation chain (PowerShell). Run from the repo root:  .\scripts\run_p3_eval.ps1
# 1) calibrate thresholds on synthetic VAL  2) extract synthetic TEST  3) eval  4) compare vs V1 baseline
# 5) (optional) printout set if data/printout/gt.jsonl exists
$ErrorActionPreference = "Stop"
$py = ".\venv\Scripts\python.exe"

& $py calibrate_thresholds.py --gt data/synth/v1/val/gt.jsonl --work reports/p3/calib_val
if ($LASTEXITCODE -ne 0) { throw "calibration failed" }

& $py -m eval.p3_runner --gt data/synth/v1/test/gt.jsonl --out reports/p3/synth_test
if ($LASTEXITCODE -ne 0) { throw "p3 runner failed" }

$gts = @("--gt", "data/synth/v1/test/gt.jsonl")
if (Test-Path data/printout/gt.jsonl) {
    & $py -m eval.p3_runner --gt data/printout/gt.jsonl --out reports/p3/printout
    Get-Content reports/p3/printout/preds.jsonl | Add-Content reports/p3/synth_test/preds_all.jsonl
    $gts += @("--gt", "data/printout/gt.jsonl")
}
Get-Content reports/p3/synth_test/preds.jsonl | Add-Content reports/p3/synth_test/preds_all.jsonl

& $py -m eval.run_eval --pred reports/p3/synth_test/preds_all.jsonl @gts --out reports/p3 --name p3_readers `
    --note "V2 P3: trained field detector + field readers; thresholds calibrated on synthetic VAL (synthetic_only)" `
    --note "synthetic test split uses held-out handwriting fonts"
& $py -m eval.compare --base reports/v1_baseline/report.json --new reports/p3/report.json --out reports/p3/comparison.md `
    --perf reports/p3/synth_test/perf.json
Remove-Item reports/p3/synth_test/preds_all.jsonl
