<#
.SYNOPSIS
  Starts the bridge now and every time you sign in, with no console window.

.NOTES
  MT5 and the bridge need a signed-in Windows session. Close the Remote Desktop
  window instead of signing out, and set up automatic sign-in for restarts
  (see the guide). Run in Windows PowerShell as Administrator, signed in as
  the same user that runs MetaTrader 5.
#>
$ErrorActionPreference = 'Stop'
$BotDir   = 'C:\bots\tv-bridge'
$TaskName = 'TradingView MT5 Bridge'

if (-not (Test-Path "$BotDir\bridge.py")) { throw 'Bridge not installed. Run 1-install-bridge.ps1 first.' }

$action   = New-ScheduledTaskAction -Execute "$BotDir\venv\Scripts\pythonw.exe" -Argument "`"$BotDir\bridge.py`"" -WorkingDirectory $BotDir
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable `
               -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null

Get-Process pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like "$BotDir\*" } | Stop-Process -Force
Start-ScheduledTask -TaskName $TaskName

$health = $null
for ($i = 0; $i -lt 15 -and -not $health; $i++) {
    Start-Sleep -Seconds 2
    try { $health = Invoke-RestMethod 'http://127.0.0.1:5000/health' -TimeoutSec 3 } catch { }
}

if ($health) {
    Write-Host 'The bridge is running.' -ForegroundColor Green
    Write-Host "Connected to MT5: $($health.mt5_connected)"
    if (-not $health.mt5_connected) { Write-Warning "Not connected to MT5 yet. Check the log: $BotDir\bridge.log" }
} else {
    Write-Warning "The bridge didn't start. Check $BotDir\bridge.log"
}
