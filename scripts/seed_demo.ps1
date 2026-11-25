# (Re)seed the mock bank and regenerate the curated demo cheques for TODAY's date
# (stale / post-dated cases are relative to the day you run this - re-run before every demo).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\seed_demo.ps1 [-Verify]
param([switch]$Verify)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".\venv\Scripts\python.exe"
if (-not (Test-Path data\synth\v1\bank_seed.json)) { throw "data\synth\v1\bank_seed.json missing - run the synthetic generator first (README)" }
& $py -m mock_bank.seed --seed-json data/synth/v1/bank_seed.json --db data/mock_bank.db
& $py -m demo.make_demo
if ($Verify) { & $py -m demo.verify_demo }
Write-Host "Demo cheques: demo\cases\  (manifest demo\cases.json). Upload them from the UI."
