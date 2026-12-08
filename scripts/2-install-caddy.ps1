<#
.SYNOPSIS
  Installs Caddy as an HTTPS front door for the bridge, with a free automatic certificate.
  Only TradingView's webhook IP addresses can reach the bridge.

.EXAMPLE
  .\2-install-caddy.ps1 -Domain alerts.example.com

.EXAMPLE
  .\2-install-caddy.ps1 -Domain alerts.example.com -AllowIP 203.0.113.10
  Also allows your own IP address, so you can test the public URL from your PC.

.NOTES
  Before running: create a DNS "A" record for the domain pointing to this VPS's IP address.
  Ports 80 and 443 must be free (stop IIS sites using them, or use another server).
#>
param(
    [Parameter(Mandatory)][string]$Domain,
    [string[]]$AllowIP = @()
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$CaddyDir  = 'C:\caddy'
$Caddyfile = Join-Path $CaddyDir 'Caddyfile'
$TaskName  = 'caddy'
# TradingView's webhook IP addresses (https://www.tradingview.com/support/solutions/43000529348)
$TradingViewIPs = @('52.89.214.238', '34.212.75.30', '54.218.53.128', '52.32.178.7')

# 1. Checks
$dns = @(Resolve-DnsName $Domain -Type A -ErrorAction SilentlyContinue | Where-Object Type -eq 'A')
if (-not $dns) { throw "$Domain has no DNS A record yet. Create one pointing to this VPS, wait a few minutes, then try again." }
Write-Host "$Domain points to: $($dns.IPAddress -join ', ')  (this must be this VPS's IP address)"

$caddyRunning = Get-Process caddy -ErrorAction SilentlyContinue
$busy = Get-NetTCPConnection -State Listen -LocalPort 80, 443 -ErrorAction SilentlyContinue |
    Where-Object { -not $caddyRunning -or $_.OwningProcess -notin $caddyRunning.Id }
if ($busy) {
    $names = ($busy | ForEach-Object { (Get-Process -Id $_.OwningProcess).ProcessName } | Sort-Object -Unique) -join ', '
    throw "Port 80 or 443 is already used by: $names. Caddy needs both ports."
}

# 2. Download the latest Caddy for Windows
Write-Host 'Downloading Caddy...'
$release = Invoke-RestMethod 'https://api.github.com/repos/caddyserver/caddy/releases/latest' -Headers @{ 'User-Agent' = 'tv-bridge-setup' }
$asset = $release.assets | Where-Object { $_.name -like 'caddy_*_windows_amd64.zip' } | Select-Object -First 1
if (-not $asset) { throw 'Could not find the Caddy Windows download on GitHub.' }
$zip = Join-Path $env:TEMP $asset.name
Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing
Get-Process caddy -ErrorAction SilentlyContinue | Stop-Process -Force
New-Item -ItemType Directory -Force -Path $CaddyDir | Out-Null
Expand-Archive $zip -DestinationPath $CaddyDir -Force
Remove-Item $zip
Write-Host "Installed Caddy $($release.tag_name) to $CaddyDir"

# 3. Caddyfile: HTTPS for the domain, bridge reachable only from TradingView (and -AllowIP)
$allowed = ($TradingViewIPs + $AllowIP) -join ' '
@"
# Caddy configuration for the TradingView to MT5 bridge
$Domain {
	@tradingview {
		remote_ip $allowed
		path /webhook
	}
	handle @tradingview {
		reverse_proxy 127.0.0.1:5000
	}
	handle {
		respond "Forbidden" 403
	}
	log {
		output file C:/caddy/access.log
	}
}
"@ | Set-Content -Path $Caddyfile -Encoding Ascii

& "$CaddyDir\caddy.exe" validate --config $Caddyfile --adapter caddyfile
if ($LASTEXITCODE -ne 0) { throw 'The Caddyfile is not valid. Check the messages above.' }

# 4. Firewall: Caddy needs 80 (certificate checks, redirect) and 443 (HTTPS)
if (-not (Get-NetFirewallRule -DisplayName 'Caddy HTTP/HTTPS' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'Caddy HTTP/HTTPS' -Direction Inbound -Protocol TCP -LocalPort 80, 443 -Action Allow | Out-Null
}

# 5. Run Caddy in the background, starting with Windows
$action    = New-ScheduledTaskAction -Execute "$CaddyDir\caddy.exe" -Argument "run --config `"$Caddyfile`" --adapter caddyfile" -WorkingDirectory $CaddyDir
$trigger   = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable `
                -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

# 6. Test HTTPS (a 403 here is GOOD: this request doesn't come from TradingView)
Write-Host 'Waiting for the certificate (up to 60 seconds)...'
$result = $null
for ($i = 0; $i -lt 12 -and -not $result; $i++) {
    Start-Sleep -Seconds 5
    try {
        Invoke-WebRequest "https://$Domain/webhook" -Method Get -UseBasicParsing -TimeoutSec 10 | Out-Null
        $result = 'reachable'
    } catch [System.Net.WebException] {
        if ($_.Exception.Response) { $result = [int]$_.Exception.Response.StatusCode }
    } catch { }
}

if ($result) {
    Write-Host "HTTPS is working on https://$Domain (answer: $result)." -ForegroundColor Green
    Write-Host 'Your TradingView webhook URL:'
    Write-Host "  https://$Domain/webhook" -ForegroundColor Yellow
} else {
    Write-Warning "HTTPS isn't answering yet. Check C:\caddy\access.log, and run '$CaddyDir\caddy.exe run --config $Caddyfile' in a window to see Caddy's messages."
}
