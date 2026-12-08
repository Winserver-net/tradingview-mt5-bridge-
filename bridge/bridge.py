"""
TradingView to MetaTrader 5 webhook bridge (self-hosted).

Receives TradingView webhook alerts and places orders in MetaTrader 5
through the official MetaTrader5 Python package.

- Listens only on 127.0.0.1. Put Caddy (or another HTTPS proxy) in front of it.
- Every alert must contain the secret passphrase from the BRIDGE_PASSPHRASE
  environment variable.
- Replies to TradingView immediately and places orders in a background
  worker, because TradingView cancels requests that take longer than 3 seconds.

Always test on a DEMO account first. This is not financial advice.
Guide: https://www.winserver.net/blog/tradingview-alerts-to-mt5-windows-vps/
"""
import hmac
import json
import logging
import os
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import MetaTrader5 as mt5

# ---------------- Settings ----------------
TERMINAL_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"
HOST = "127.0.0.1"          # keep this: only the HTTPS proxy on this server can connect
PORT = 5000
MAGIC = 20261207            # ID so the bridge only manages its own trades
DEFAULT_LOTS = 0.01         # used when the alert doesn't say how many lots
MAX_LOTS = 0.10             # alerts asking for more than this are rejected
ALLOWED_SYMBOLS = []        # e.g. ["USDJPY", "EURUSD"]; empty = allow any symbol
SYMBOL_SUFFIX = ""          # e.g. "m" if your broker calls it "USDJPYm"
SYMBOL_MAP = {}             # e.g. {"XAUUSD": "GOLD"} for names that differ completely
DEVIATION = 20              # max slippage in points
CLOSE_OPPOSITE = True       # close the bridge's opposite trades before opening a new one
DEMO_ONLY = True            # refuse to trade on a real account
DUPLICATE_SECONDS = 10      # ignore an identical alert received again within this time
LOG_FILE = os.environ.get("BRIDGE_LOG_FILE", r"C:\bots\tv-bridge\bridge.log")
# ------------------------------------------

def read_passphrase():
    """BRIDGE_PASSPHRASE from the environment, or straight from the Windows registry
    (machine variable) if this process started before it was set."""
    value = os.environ.get("BRIDGE_PASSPHRASE", "")
    if not value and sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                 r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")
            value = winreg.QueryValueEx(key, "BRIDGE_PASSPHRASE")[0]
        except OSError:
            value = ""
    return value


PASSPHRASE = read_passphrase()
MAX_BODY_BYTES = 4096
ACTIONS = {"buy", "sell", "close"}
# TradingView's {{strategy.market_position}} values, so strategy exits close trades
SYNONYMS = {"long": "buy", "short": "sell", "flat": "close"}

handlers = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stderr is not None:  # no console when run with pythonw.exe
    handlers.append(logging.StreamHandler())
logging.basicConfig(level=logging.INFO, handlers=handlers,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tv-bridge")

orders = queue.Queue()
recent = {}                 # alert fingerprint -> time received
recent_lock = threading.Lock()
state = {"connected": False}


class AlertError(ValueError):
    """An alert that is understood but not allowed."""


# ---------------- Alert checks ----------------
def broker_symbol(tv_symbol):
    """Turn a TradingView ticker such as 'FX:USDJPY' into the broker's symbol name."""
    name = tv_symbol.split(":")[-1].strip().upper()
    if not name:
        raise AlertError("symbol is empty")
    if ALLOWED_SYMBOLS and name not in [s.upper() for s in ALLOWED_SYMBOLS]:
        raise AlertError(f"symbol {name} is not in ALLOWED_SYMBOLS")
    return SYMBOL_MAP.get(name, name + SYMBOL_SUFFIX)


def parse_alert(body):
    """Check an alert and return a clean order request. Raises PermissionError or AlertError."""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise AlertError("the alert message is not valid JSON")
    if not isinstance(data, dict):
        raise AlertError("the alert message must be a JSON object")
    if not hmac.compare_digest(str(data.get("passphrase", "")), PASSPHRASE):
        raise PermissionError("wrong passphrase")

    action = str(data.get("action", "")).strip().lower()
    action = SYNONYMS.get(action, action)
    if action not in ACTIONS:
        raise AlertError("action must be buy, sell, close, long, short or flat")
    symbol = broker_symbol(str(data.get("symbol", "")))

    try:
        lots = float(data.get("lots", DEFAULT_LOTS))
        sl_points = int(data.get("sl_points", 0))
        tp_points = int(data.get("tp_points", 0))
    except (TypeError, ValueError):
        raise AlertError("lots, sl_points and tp_points must be numbers")
    if action != "close" and not 0 < lots <= MAX_LOTS:
        raise AlertError(f"lots must be more than 0 and no more than MAX_LOTS ({MAX_LOTS})")
    if sl_points < 0 or tp_points < 0:
        raise AlertError("sl_points and tp_points can't be negative")

    comment = str(data.get("comment", "tv-bridge"))[:26]
    return {"action": action, "symbol": symbol, "lots": lots,
            "sl_points": sl_points, "tp_points": tp_points, "comment": comment}


def is_duplicate(order):
    """True if the same alert arrived within DUPLICATE_SECONDS (TradingView can resend)."""
    key = json.dumps(order, sort_keys=True)
    now = time.monotonic()
    with recent_lock:
        for k, t in list(recent.items()):
            if now - t > DUPLICATE_SECONDS:
                del recent[k]
        if key in recent:
            return True
        recent[key] = now
    return False


# ---------------- MetaTrader 5 (worker thread only) ----------------
def connect():
    """Connect to the terminal and check the account is safe to use."""
    if not mt5.initialize(TERMINAL_PATH):
        log.error("initialize() failed: %s", mt5.last_error())
        return False
    account = mt5.account_info()
    if account is None:
        log.error("Not logged in to a trading account: %s", mt5.last_error())
        mt5.shutdown()
        return False
    if DEMO_ONLY and account.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        log.error("Account %s is not a demo account and DEMO_ONLY is True. No orders will be placed.",
                  account.login)
        mt5.shutdown()
        return False
    if not mt5.terminal_info().trade_allowed:
        log.warning("Algo Trading is off in the terminal. Orders will be rejected.")
    log.info("Connected to MT5: account %s on %s", account.login, account.server)
    return True


def choose_filling(request):
    """Pick a filling mode the broker accepts for this symbol."""
    for filling in (mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_RETURN):
        request["type_filling"] = filling
        check = mt5.order_check(request)
        if check is not None and check.retcode == 0:
            return
    # None passed the check: send anyway so the broker's reason is logged


def send_order(symbol, order_type, volume, sl_points=0, tp_points=0, position=None, comment="tv-bridge"):
    """Open a new trade, or close an existing one when position is given."""
    if not mt5.symbol_select(symbol, True):
        log.error("Symbol %s not found at your broker. Check SYMBOL_SUFFIX / SYMBOL_MAP.", symbol)
        return False
    tick = mt5.symbol_info_tick(symbol)
    info = mt5.symbol_info(symbol)
    if tick is None or info is None:
        log.error("No price for %s: %s", symbol, mt5.last_error())
        return False
    is_buy = order_type == mt5.ORDER_TYPE_BUY
    price = tick.ask if is_buy else tick.bid
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": order_type,
        "price": price,
        "deviation": DEVIATION,
        "magic": MAGIC,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if position is None:
        if sl_points:
            gap = sl_points * info.point
            request["sl"] = round(price - gap if is_buy else price + gap, info.digits)
        if tp_points:
            gap = tp_points * info.point
            request["tp"] = round(price + gap if is_buy else price - gap, info.digits)
    else:
        request["position"] = position
    choose_filling(request)
    result = mt5.order_send(request)
    if result is None:
        log.error("order_send() failed: %s", mt5.last_error())
        return False
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        log.error("Order rejected: retcode=%s %s", result.retcode, result.comment)
        return False
    what = "Closed" if position else ("Bought" if is_buy else "Sold")
    log.info("%s %s %s at %s (order %s)", what, volume, symbol, result.price, result.order)
    return True


def close_positions(symbol, keep_type=None):
    """Close the bridge's own positions on a symbol, except those of keep_type."""
    mine = [p for p in (mt5.positions_get(symbol=symbol) or []) if p.magic == MAGIC]
    for p in mine:
        if keep_type is not None and p.type == keep_type:
            continue
        close_type = mt5.ORDER_TYPE_SELL if p.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
        send_order(symbol, close_type, p.volume, position=p.ticket)


def execute(order):
    symbol = order["symbol"]
    if order["action"] == "close":
        close_positions(symbol)
        return
    is_buy = order["action"] == "buy"
    if CLOSE_OPPOSITE:
        close_positions(symbol, keep_type=mt5.POSITION_TYPE_BUY if is_buy else mt5.POSITION_TYPE_SELL)
    send_order(symbol, mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL, order["lots"],
               order["sl_points"], order["tp_points"], comment=order["comment"])


def worker():
    """Places orders one at a time. All MetaTrader5 calls happen in this thread."""
    state["connected"] = connect()
    while True:
        order = orders.get()
        try:
            if not state["connected"] or mt5.terminal_info() is None:
                state["connected"] = connect()
            if state["connected"]:
                execute(order)
            else:
                log.error("Skipped %s %s: not connected to MT5.", order["action"], order["symbol"])
        except Exception:
            log.exception("Unexpected error while placing an order. Will reconnect.")
            mt5.shutdown()
            state["connected"] = False
        finally:
            orders.task_done()


# ---------------- Web server ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "tv-bridge"
    sys_version = ""

    def reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok", "mt5_connected": state["connected"],
                             "orders_waiting": orders.qsize()})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/webhook":
            return self.reply(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY_BYTES:
            return self.reply(400, {"error": "empty or too large"})
        body = self.rfile.read(length)
        try:
            order = parse_alert(body)
        except PermissionError:
            log.warning("Rejected alert with a wrong passphrase from %s",
                        self.headers.get("X-Forwarded-For", self.client_address[0]))
            return self.reply(401, {"error": "unauthorized"})
        except AlertError as e:
            log.warning("Rejected alert: %s", e)
            return self.reply(400, {"error": str(e)})
        if is_duplicate(order):
            log.info("Ignored duplicate alert: %s %s", order["action"], order["symbol"])
            return self.reply(200, {"status": "duplicate ignored"})
        orders.put(order)
        log.info("Accepted alert: %s %s %s lots", order["action"], order["symbol"], order["lots"])
        # Reply 200 for anything we understood, so TradingView doesn't resend it.
        self.reply(200, {"status": "accepted"})

    def log_message(self, fmt, *args):
        pass  # requests are logged above


def main():
    if len(PASSPHRASE) < 16:
        log.error("BRIDGE_PASSPHRASE is missing or shorter than 16 characters. "
                  "Run scripts\\1-install-bridge.ps1, then open a new PowerShell window.")
        raise SystemExit(1)
    threading.Thread(target=worker, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log.info("Bridge listening on http://%s:%s/webhook (DEMO_ONLY=%s, MAX_LOTS=%s)",
             HOST, PORT, DEMO_ONLY, MAX_LOTS)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        mt5.shutdown()


if __name__ == "__main__":
    main()
