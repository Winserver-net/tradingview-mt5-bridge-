<#
.SYNOPSIS
  Sends a test alert to the bridge on this VPS, exactly like TradingView would.

.EXAMPLE
  .\4-test-alert.ps1                       # buy 0.01 USDJPY
  .\4-test-alert.ps1 -Action close         # close the bridge's USDJPY trades
  .\4-test-alert.ps1 -Action sell -Symbol EURUSD -Lots 0.02

.NOTES
  Use a DEMO account. This places a real order on whatever account MT5 is logged in to.
#>
param(
    [ValidateSet('buy', 'sell', 'close')][string]$Action = 'buy',
    [string]$Symbol = 'USDJPY',
    [double]$Lots = 0.01,
    [int]$SlPoints = 300,
    [int]$TpPoints = 600
)
$pass = [Environment]::GetEnvironmentVariable('BRIDGE_PASSPHRASE', 'Machine')
if (-not $pass) { throw 'BRIDGE_PASSPHRASE is not set. Run 1-install-bridge.ps1 first.' }

$body = @{
    passphrase = $pass
    action     = $Action
    symbol     = $Symbol
    lots       = $Lots
    sl_points  = $SlPoints
    tp_points  = $TpPoints
    comment    = 'test alert'
} | ConvertTo-Json

try {
    $r = Invoke-RestMethod 'http://127.0.0.1:5000/webhook' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 5
    Write-Host "Bridge answered: $($r.status)" -ForegroundColor Green
} catch {
    $msg = if ($_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }
    Write-Warning "Bridge answered with an error: $msg"
}

Start-Sleep -Seconds 3
Write-Host ''
Write-Host 'Last lines of the bridge log:'
Get-Content 'C:\bots\tv-bridge\bridge.log' -Tail 6 -ErrorAction SilentlyContinue
