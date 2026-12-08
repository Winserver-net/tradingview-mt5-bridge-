# TradingView Alert Messages

Paste one of these into the **Message** box of your TradingView alert. Replace `YOUR-PASSPHRASE` with the passphrase shown by `1-install-bridge.ps1`.

In the alert's **Notifications** tab, tick **Webhook URL** and enter `https://your-domain/webhook`.

## Pine Script strategy (recommended)

Follows your strategy exactly: opens, reverses and closes trades as the strategy does.

```json
{"passphrase": "YOUR-PASSPHRASE", "action": "{{strategy.market_position}}", "symbol": "{{ticker}}", "lots": 0.01, "sl_points": 300, "tp_points": 600}
```

`{{strategy.market_position}}` is `long`, `short` or `flat` after each order. The bridge turns these into buy, sell and close.

## Indicator alerts

Create one alert per action.

**Buy**
```json
{"passphrase": "YOUR-PASSPHRASE", "action": "buy", "symbol": "{{ticker}}", "lots": 0.01, "sl_points": 300, "tp_points": 600}
```

**Sell**
```json
{"passphrase": "YOUR-PASSPHRASE", "action": "sell", "symbol": "{{ticker}}", "lots": 0.01, "sl_points": 300, "tp_points": 600}
```

**Close the bridge's trades on this symbol**
```json
{"passphrase": "YOUR-PASSPHRASE", "action": "close", "symbol": "{{ticker}}"}
```

## Fields

| Field | Required | Meaning |
|---|---|---|
| `passphrase` | Yes | Your secret passphrase. Alerts without it are rejected |
| `action` | Yes | `buy`, `sell`, `close` (or `long`, `short`, `flat`) |
| `symbol` | Yes | TradingView ticker, e.g. `USDJPY` or `FX:USDJPY`. Set `SYMBOL_SUFFIX` / `SYMBOL_MAP` in bridge.py if your broker uses different names |
| `lots` | No | Trade size. Default `DEFAULT_LOTS`, never more than `MAX_LOTS` |
| `sl_points` | No | Stop loss distance in points (USDJPY: 300 points = 30 pips) |
| `tp_points` | No | Take profit distance in points |
| `comment` | No | Order comment shown in MT5 (max 26 characters) |

**Tip:** The message must be valid JSON, so keep the double quotes and don't add a comma after the last field.
