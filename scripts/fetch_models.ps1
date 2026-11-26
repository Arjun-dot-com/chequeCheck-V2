# Download the ACTIVE model weights listed in models/registry.json from a GitHub Release and verify each
# file's sha256 against the registry. A file whose hash does not match is deleted and the script fails.
#
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\fetch_models.ps1 [-Repo owner/name] [-Tag models-v1] [-Force]
# Release assets are named "<task>__<version>.pt" (create them with scripts\package_models.ps1).
param(
    [string]$Repo = "Arjun-dot-com/chequeCheck-V2",
    [string]$Tag = "models-v1",
    [switch]$Force
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$ProgressPreference = "SilentlyContinue"
# Windows PowerShell 5.1 may default to TLS 1.0/1.1, which GitHub refuses ("connection closed unexpectedly")
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$reg = Get-Content models\registry.json -Raw | ConvertFrom-Json
$active = @($reg.models | Where-Object { $_.status -eq "active" })
if ($active.Count -eq 0) { throw "no active models in models\registry.json" }
$failed = 0
foreach ($m in $active) {
    $dest = $m.file_path -replace "/", "\"
    $asset = "$($m.task)__$($m.version).pt"
    if ((Test-Path $dest) -and -not $Force) {
        if ((Get-FileHash $dest -Algorithm SHA256).Hash.ToLower() -eq $m.sha256) { Write-Host "ok (present)  $asset"; continue }
        Write-Warning "$dest exists but its sha256 does not match the registry - re-downloading"
    }
    New-Item -ItemType Directory -Force (Split-Path $dest -Parent) | Out-Null
    $url = "https://github.com/$Repo/releases/download/$Tag/$asset"
    $tmp = "$dest.download"  # never overwrite an existing file until the new one is verified
    try { Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing }
    catch { Remove-Item $tmp -Force -ErrorAction SilentlyContinue; Write-Warning "download failed: $url ($($_.Exception.Message))"; $failed++; continue }
    $hash = (Get-FileHash $tmp -Algorithm SHA256).Hash.ToLower()
    if ($hash -ne $m.sha256) {
        Remove-Item $tmp -Force
        Write-Warning "sha256 MISMATCH for $asset (got $hash, registry $($m.sha256)) - download deleted"
        $failed++
    } else { Move-Item $tmp $dest -Force; Write-Host "ok (verified) $asset -> $dest" }
}
if ($failed -gt 0) { Write-Warning "$failed model(s) missing or unverified; /health will report those components as unavailable."; exit 1 }
Write-Host "All active models present and sha256-verified."
