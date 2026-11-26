# Start the mock core bank (:8001) and the ChequeCheck API (:8000, serving the built front end).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File scripts\start_all.ps1
# Stop with:          powershell -ExecutionPolicy Bypass -File scripts\stop_all.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".\venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "venv missing - follow README 'Install' first" }
if (-not (Test-Path .env)) { throw ".env missing - copy .env.example to .env and set the secrets (README)" }
if (-not (Test-Path frontend\dist\index.html)) {
    Write-Host "Building front end..."
    Push-Location frontend; npm install --no-audit --no-fund; npm run build; Pop-Location
}
if (-not (Test-Path data\mock_bank.db)) {
    Write-Host "Mock bank DB missing - seeding (scripts\seed_demo.ps1 does this too)"
    & $py -m mock_bank.seed --seed-json data/synth/v1/bank_seed.json --db data/mock_bank.db
}
New-Item -ItemType Directory -Force data\logs | Out-Null
$env:MOCK_BANK_DB = "data/mock_bank.db"
$env:MOCK_BANK_URL = "http://127.0.0.1:8001"
# Detached launch: cmd.exe does the log redirection and Start-Process uses ShellExecute (no -Redirect* params),
# so the servers inherit NO handles from this script. Callers may pipe or redirect this script's output safely.
function Start-Detached([string]$module, [int]$port, [string]$log) {
    $cmdline = "/c `"`"$((Resolve-Path $py).Path)`" -m uvicorn $module --host 127.0.0.1 --port $port > data\logs\$log.out.log 2> data\logs\$log.err.log`""
    return Start-Process -FilePath "cmd.exe" -ArgumentList $cmdline -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru
}
$bank = Start-Detached "mock_bank.app:app" 8001 "mock_bank"
$api = Start-Detached "app:app" 8000 "api"
"$($bank.Id) $($api.Id)" | Set-Content data\logs\pids.txt
Write-Host "Started mock bank (pid $($bank.Id)) and API (pid $($api.Id)); loading models..."
$ok = $false
$deadline = (Get-Date).AddMinutes(4)
while ((Get-Date) -lt $deadline) {
    if ($api.HasExited -or $bank.HasExited) {  # fail fast: a crashed process will never become healthy
        Write-Warning "A server exited during startup. Last lines of the logs:"
        Get-Content data\logs\api.err.log -Tail 15 -ErrorAction SilentlyContinue
        Get-Content data\logs\mock_bank.err.log -Tail 5 -ErrorAction SilentlyContinue
        & (Join-Path $PSScriptRoot "stop_all.ps1")
        exit 1
    }
    try { if ((Invoke-WebRequest http://127.0.0.1:8000/healthz -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { $ok = $true; break } } catch { }
    Start-Sleep -Seconds 1
}
if (-not $ok) { Write-Warning "API did not become healthy in 4 minutes - see data\logs\api.err.log"; exit 1 }
Write-Host "Ready: http://127.0.0.1:8000/   (users: uploader, reviewer, checker, bank_admin, auditor - passwords in .env)"
