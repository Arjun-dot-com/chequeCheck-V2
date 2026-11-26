# Copy the ACTIVE model weights into dist\release_assets\ with the asset names fetch_models.ps1 expects
# ("<task>__<version>.pt"), verify their sha256 against the registry, and print the upload command.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\package_models.ps1 [-Tag models-v1]
param([string]$Tag = "models-v1")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$out = "dist\release_assets"
New-Item -ItemType Directory -Force $out | Out-Null
$reg = Get-Content models\registry.json -Raw | ConvertFrom-Json
$files = @()
foreach ($m in @($reg.models | Where-Object { $_.status -eq "active" })) {
    $src = $m.file_path -replace "/", "\"
    if (-not (Test-Path $src)) { throw "missing $src for $($m.id)" }
    if ((Get-FileHash $src -Algorithm SHA256).Hash.ToLower() -ne $m.sha256) { throw "sha256 mismatch for $src - refusing to package" }
    $dst = Join-Path $out "$($m.task)__$($m.version).pt"
    Copy-Item $src $dst -Force
    $files += $dst
    Write-Host "packaged $dst  sha256 $($m.sha256)"
}
$manifest = @($reg.models | Where-Object { $_.status -eq "active" } | ForEach-Object { "$($_.task)__$($_.version).pt  $($_.sha256)" })
$manifest | Set-Content (Join-Path $out "SHA256SUMS.txt")
Write-Host ""
Write-Host "Upload (GitHub CLI):"
Write-Host "  gh release create $Tag $($files -join ' ') $out\SHA256SUMS.txt --title `"Model weights $Tag`" --notes `"Weights for ChequeCheck V2; verified by scripts/fetch_models.ps1`""
