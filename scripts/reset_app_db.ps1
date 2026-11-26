# Reset the main app database for a clean demo, keeping a backup.
# Moves data\app.db (+ SQLite -wal/-shm) and the image store data\store\ to data\backup\<timestamp>\.
# Users are re-created from .env on the next API start (seed_users); the audit chain starts fresh.
# Stop the stack first (scripts\stop_all.ps1). The mock bank (data\mock_bank.db) is untouched - use seed_demo.ps1.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\reset_app_db.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$listening = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($listening) { throw "something is listening on :8000 - run scripts\stop_all.ps1 first" }
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$bak = "data\backup\$stamp"
New-Item -ItemType Directory -Force $bak | Out-Null
$moved = 0
foreach ($f in @("data\app.db", "data\app.db-wal", "data\app.db-shm")) {
    if (Test-Path $f) { Move-Item $f $bak; $moved++ }
}
if (Test-Path data\store) { Move-Item data\store (Join-Path $bak "store"); $moved++ }
if ($moved -eq 0) { Remove-Item $bak; Write-Host "nothing to reset (no data\app.db)"; exit 0 }
Write-Host "Backed up to $bak ; data\app.db will be re-created empty on the next API start."
Write-Host "Restore: stop the stack, then move $bak\app.db (and store\) back into data\."
