# Expose the local app (http://localhost:8000) on a temporary public https URL via Cloudflare quick tunnels.
# Requirements: cloudflared installed (winget install --id Cloudflare.cloudflared) and scripts\start_all.ps1 running.
# IMPORTANT: the demo is served FROM THIS LAPTOP - it must stay on, awake and online for the whole demo,
# and the URL changes every time the tunnel restarts. Anyone with the URL reaches the login page, so use
# strong passwords in .env and stop the tunnel (Ctrl+C) when the demo ends. Synthetic data only.
$ErrorActionPreference = "Stop"
if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    throw "cloudflared not found. Install: winget install --id Cloudflare.cloudflared"
}
try { Invoke-WebRequest http://127.0.0.1:8000/healthz -UseBasicParsing -TimeoutSec 3 | Out-Null }
catch { throw "API not running on :8000 - start it with scripts\start_all.ps1" }
Write-Host "Starting tunnel; copy the https://...trycloudflare.com URL it prints. Ctrl+C to stop."
cloudflared tunnel --url http://localhost:8000
