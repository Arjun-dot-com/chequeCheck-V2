# (Re)seed the mock bank and regenerate the curated demo cheques.
# Deterministic: the same -Date (and the same data\synth\v1\bank_seed.json) gives byte-identical demo images.
# Stale / post-dated cases are relative to -Date (default: today) - for a live demo re-run this on the demo day.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\seed_demo.ps1 [-Date YYYY-MM-DD] [-Verify]
param([string]$Date = "", [switch]$Verify)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".\venv\Scripts\python.exe"
if (-not (Test-Path data\synth\v1\bank_seed.json)) { throw "data\synth\v1\bank_seed.json missing - run the synthetic generator first (README)" }
& $py -m mock_bank.seed --seed-json data/synth/v1/bank_seed.json --db data/mock_bank.db
if ($LASTEXITCODE -ne 0) { throw "mock bank seeding failed" }
if ($Date) { & $py -m demo.make_demo --date $Date } else { & $py -m demo.make_demo }
if ($LASTEXITCODE -ne 0) { throw "demo generation failed" }
if ($Verify) {
    if ($Date -and $Date -ne (Get-Date -Format "yyyy-MM-dd")) { Write-Warning "verify_demo uses today's date; the set was generated for $Date" }
    & $py -m demo.verify_demo
}
Write-Host "Demo cheques: demo\cases\  (manifest demo\cases.json). Upload them from the UI."
