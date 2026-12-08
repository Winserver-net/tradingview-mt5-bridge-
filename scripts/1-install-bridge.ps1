<#
.SYNOPSIS
  Installs the TradingView to MT5 bridge in C:\bots\tv-bridge and creates a secret passphrase.

.NOTES
  Requires 64-bit Python 3.12. Run in Windows PowerShell as Administrator.
  Guide: https://www.winserver.net/blog/tradingview-alerts-to-mt5-windows-vps/
#>
param(
    [switch]$Force   # overwrite an existing bridge.py (your settings in it will be replaced)
)
$ErrorActionPreference = 'Stop'
$BotDir = 'C:\bots\tv-bridge'
$Source = Join-Path $PSScriptRoot '..\bridge\bridge.py'

# 1. Python 3.12
$pyOk = $false
try { & py -3.12 --version *> $null; $pyOk = ($LASTEXITCODE -eq 0) } catch { }
if (-not $pyOk) {
    throw 'Python 3.12 was not found. Install it with "winget install -e --id Python.Python.3.12", reopen PowerShell, then run this script again.'
}

# 2. Folder, virtual environment and the MetaTrader5 package
New-Item -ItemType Directory -Force -Path $BotDir | Out-Null
if (-not (Test-Path "$BotDir\venv\Scripts\python.exe")) {
    Write-Host 'Creating the Python virtual environment...'
    & py -3.12 -m venv "$BotDir\venv"
}
& "$BotDir\venv\Scripts\python.exe" -m pip install --upgrade --quiet pip MetaTrader5
if ($LASTEXITCODE -ne 0) { throw 'pip could not install the MetaTrader5 package.' }

# 3. Copy the bridge (keeps your edited copy unless -Force is used)
if (-not (Test-Path $Source)) { throw "bridge.py not found next to this script ($Source)." }
if ((Test-Path "$BotDir\bridge.py") -and -not $Force) {
    Write-Host "Kept your existing $BotDir\bridge.py (use -Force to replace it)."
} else {
    Copy-Item $Source "$BotDir\bridge.py" -Force
    Write-Host "Copied bridge.py to $BotDir"
}

# 4. Secret passphrase (created once, stored as a machine environment variable)
$pass = [Environment]::GetEnvironmentVariable('BRIDGE_PASSPHRASE', 'Machine')
if (-not $pass) {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pass = ([Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', '').Substring(0, 32)
    [Environment]::SetEnvironmentVariable('BRIDGE_PASSPHRASE', $pass, 'Machine')
    Write-Host 'Created a new passphrase.'
}

Write-Host ''
Write-Host 'Installed.' -ForegroundColor Green
Write-Host "Your bridge passphrase (put it in every TradingView alert message):"
Write-Host "  $pass" -ForegroundColor Yellow
Write-Host ''
Write-Host "Next: open $BotDir\bridge.py in Notepad and check TERMINAL_PATH and the other settings at the top."
Write-Host "To see the passphrase again later: [Environment]::GetEnvironmentVariable('BRIDGE_PASSPHRASE','Machine')"
