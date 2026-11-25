# Create .env (gitignored) with a random JWT secret and random passwords for the five demo users.
# Refuses to overwrite an existing .env. Prints the generated passwords once - store them safely.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
if (Test-Path .env) { Write-Host ".env already exists - not overwritten."; exit 0 }
function New-Secret([int]$bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return ([BitConverter]::ToString($b) -replace "-", "").ToLower()
}
$lines = @("# local secrets - never commit", "CHEQUECHECK_JWT_SECRET=$(New-Secret 32)")
foreach ($r in "UPLOADER", "REVIEWER", "CHECKER", "BANK_ADMIN", "AUDITOR") {
    $pw = New-Secret 9
    $lines += "CHEQUECHECK_PASSWORD_$r=$pw"
    Write-Host ("{0,-11} {1}" -f $r.ToLower(), $pw)
}
$lines += "MOCK_BANK_URL=http://127.0.0.1:8001", "MOCK_BANK_DB=data/mock_bank.db"
$lines | Set-Content -Encoding utf8 .env
Write-Host "Wrote .env"
