# TradingView to MT5 Bridge (Self-Hosted, Free)

Send TradingView alerts straight to **MetaTrader 5** on your own Windows VPS. No monthly subscription: a small Python bridge receives TradingView webhooks and places orders through the official [MetaTrader5](https://pypi.org/project/MetaTrader5/) package.

Full step-by-step guide: **[How to Send TradingView Alerts to MT5 on a Windows VPS](https://www.winserver.net/blog/tradingview-alerts-to-mt5-windows-vps/)**

```
TradingView alert ──HTTPS──▶ Caddy (port 443) ──▶ bridge.py (127.0.0.1:5000) ──▶ MetaTrader 5 ──▶ your broker
```

## Features

- **Free and self-hosted:** runs on your own Windows VPS next to MT5
- **HTTPS with a free automatic certificate** (Caddy)
- **Only TradingView can reach it:** Caddy blocks every IP address except TradingView's four webhook addresses
- **Secret passphrase** in every alert, stored as an environment variable, never in code
- **Replies within milliseconds:** orders are placed in the background, well inside TradingView's 3-second limit
- **Safety limits:** demo-only mode, maximum lot size, optional symbol allowlist, duplicate alert protection
- **Follows your strategy:** supports `{{strategy.market_position}}`, so exits close trades instead of opening new ones
- **Only manages its own trades** (magic number), never your manual trades or other EAs

## Requirements

- **TradingView:** a paid plan with webhook alerts, and **2-factor authentication** turned on (TradingView requires it for webhooks)
- **A domain or subdomain** (e.g. `alerts.example.com`) with a DNS **A record** pointing to your VPS
- **Windows VPS or PC** with a public IPv4 address, ports **80 and 443** free (TradingView only sends to ports 80 and 443)
- **MetaTrader 5** from your broker, logged in with **Algo Trading** turned on
- **64-bit Python 3.12** (`winget install -e --id Python.Python.3.12`)

## What's in this repository

| File | What it does |
|---|---|
| `bridge/bridge.py` | The bridge. Settings are at the top of the file |
| `scripts/1-install-bridge.ps1` | Creates `C:\bots\tv-bridge`, installs the MetaTrader5 package, creates your passphrase |
| `scripts/2-install-caddy.ps1` | Installs Caddy with HTTPS for your domain, allowing only TradingView's IP addresses |
| `scripts/3-start-bridge.ps1` | Starts the bridge now and at every sign-in, with no console window |
| `scripts/4-test-alert.ps1` | Sends a test alert on the VPS, exactly like TradingView would |
| `examples/alert-messages.md` | Ready-to-paste TradingView alert messages |
| `tests/test_bridge.py` | Automated tests with a fake MT5 (run anywhere: `python -m unittest discover -s tests`) |

## Quick start

On the VPS, click **Code → Download ZIP**, extract it, then open **PowerShell as Administrator** in the extracted folder:

```powershell
cd .\scripts
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force

.\1-install-bridge.ps1                               # note the passphrase it shows
notepad C:\bots\tv-bridge\bridge.py                  # check TERMINAL_PATH and the settings
.\2-install-caddy.ps1 -Domain alerts.example.com     # your domain
.\3-start-bridge.ps1
.\4-test-alert.ps1                                   # places a 0.01 lot test trade (demo account!)
.\4-test-alert.ps1 -Action close
```

Then in TradingView, create an alert, tick **Webhook URL**, enter `https://alerts.example.com/webhook`, and paste a message from [`examples/alert-messages.md`](examples/alert-messages.md).

## Settings (top of bridge.py)

| Setting | Default | Meaning |
|---|---|---|
| `TERMINAL_PATH` | `C:\Program Files\MetaTrader 5\terminal64.exe` | Your broker's MT5 terminal |
| `DEMO_ONLY` | `True` | Refuses to trade on a real account. Change only after testing |
| `MAX_LOTS` | `0.10` | Alerts asking for more are rejected |
| `DEFAULT_LOTS` | `0.01` | Used when an alert has no `lots` |
| `ALLOWED_SYMBOLS` | `[]` (any) | e.g. `["USDJPY", "EURUSD"]` |
| `SYMBOL_SUFFIX` / `SYMBOL_MAP` | none | Match your broker's symbol names, e.g. `USDJPYm` |
| `CLOSE_OPPOSITE` | `True` | Close the bridge's opposite trades before opening a new one |

After changing settings, restart the bridge: `Stop-ScheduledTask "TradingView MT5 Bridge"; Start-ScheduledTask "TradingView MT5 Bridge"`.

## Security

- The bridge listens on **127.0.0.1 only**. Never change `HOST` to `0.0.0.0`.
- Caddy only forwards `/webhook` requests from TradingView's IP addresses (`52.89.214.238`, `34.212.75.30`, `54.218.53.128`, `52.32.178.7`). Everything else gets 403.
- Every alert must contain your passphrase. Treat it like a password: anyone with it and an allowed IP could trade on your account.
- Keep `DEMO_ONLY = True` and a low `MAX_LOTS` until you trust your setup.

## Logs

- Bridge: `C:\bots\tv-bridge\bridge.log`
- Caddy: `C:\caddy\access.log`
- TradingView: the **Alerts → Log** tab shows webhook delivery status

## Disclaimer

Educational example, provided as-is under the [MIT License](LICENSE). Not financial advice. Automated trading can lose money quickly: test on a demo account first and check that your broker allows automated trading.

---

Maintained by [Winserver](https://www.winserver.net/), Windows VPS hosting in Osaka, Japan. More scripts: [github.com/Winserver-net](https://github.com/Winserver-net)
