# Creates .env for the real local system with random secrets, and setup-code.txt with the one-time
# code for creating the first administrator. Run by start.cmd; never overwrites an existing .env.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$envFile = Join-Path $root '.env'
if (Test-Path $envFile) { exit 0 }

function New-Secret([int]$bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return -join ($b | ForEach-Object { $_.ToString('x2') })
}
$alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
$b = New-Object byte[] 16
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
$code = -join ($b | ForEach-Object { $alphabet[$_ % $alphabet.Length] })
$code = $code.Substring(0,4) + '-' + $code.Substring(4,4) + '-' + $code.Substring(8,4) + '-' + $code.Substring(12,4)

$lines = @(
  "# Created by start.cmd on $(Get-Date -Format s). Keep this file private; do not copy it elsewhere.",
  "SECRET_KEY=$(New-Secret 32)",
  "DB_PASSWORD=$(New-Secret 18)",
  "SETUP_CODE=$code",
  "WEB_PORT=8095"
)
Set-Content -Path $envFile -Value $lines -Encoding ascii
Set-Content -Path (Join-Path $root 'setup-code.txt') -Encoding ascii -Value @(
  "Setup code for the first administrator:",
  "",
  "    $code",
  "",
  "Open http://localhost:8095 and enter this code with your name, email and a password.",
  "It works only once, while the system has no users. Delete this file after setup."
)
