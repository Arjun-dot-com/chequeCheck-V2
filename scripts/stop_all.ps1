# Stop the processes started by scripts\start_all.ps1 (whole process trees: cmd -> venv launcher -> python).
Set-Location (Split-Path $PSScriptRoot -Parent)
if (Test-Path data\logs\pids.txt) {
    foreach ($p in (Get-Content data\logs\pids.txt).Split(" ")) {
        if ($p) { & taskkill.exe /PID $p /T /F 2>$null | Out-Null }
    }
    Remove-Item data\logs\pids.txt
    Write-Host "Stopped."
} else { Write-Host "No pids file - nothing to stop." }
