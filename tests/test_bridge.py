"""
Tests for bridge.py using a fake MetaTrader5 module, so they run on any computer
without MT5 or a broker account:

    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace as NS

PASSPHRASE = "test-passphrase-1234567890"
os.environ["BRIDGE_PASSPHRASE"] = PASSPHRASE
os.environ["BRIDGE_LOG_FILE"] = os.path.join(tempfile.gettempdir(), "tv-bridge-test.log")


# ---------- fake MetaTrader5 ----------
fake = types.ModuleType("MetaTrader5")
fake.ORDER_TYPE_BUY, fake.ORDER_TYPE_SELL = 0, 1
fake.POSITION_TYPE_BUY, fake.POSITION_TYPE_SELL = 0, 1
fake.TRADE_ACTION_DEAL = 1
fake.ORDER_TIME_GTC = 0
fake.ORDER_FILLING_FOK, fake.ORDER_FILLING_IOC, fake.ORDER_FILLING_RETURN = 0, 1, 2
fake.TRADE_RETCODE_DONE = 10009
fake.ACCOUNT_TRADE_MODE_DEMO, fake.ACCOUNT_TRADE_MODE_REAL = 0, 2
fake.sent = []
fake.positions = []
fake.account_mode = 0
fake.known_symbols = {"USDJPY", "EURUSD"}
fake.initialize = lambda path=None: True
fake.shutdown = lambda: None
fake.last_error = lambda: (0, "ok")
fake.account_info = lambda: NS(login=123456, server="Demo-Server", trade_mode=fake.account_mode)
fake.terminal_info = lambda: NS(trade_allowed=True)
fake.symbol_select = lambda s, on: s in fake.known_symbols
fake.symbol_info_tick = lambda s: NS(bid=150.000, ask=150.020)
fake.symbol_info = lambda s: NS(point=0.001, digits=3)
fake.order_check = lambda r: NS(retcode=0 if r["type_filling"] == fake.ORDER_FILLING_IOC else 10030)
fake.positions_get = lambda symbol=None: [p for p in fake.positions if p.symbol == symbol]


def _order_send(request):
    fake.sent.append(dict(request))
    return NS(retcode=fake.TRADE_RETCODE_DONE, comment="done", price=request["price"], order=len(fake.sent))


fake.order_send = _order_send
sys.modules["MetaTrader5"] = fake

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bridge"))
import bridge  # noqa: E402

bridge.PASSPHRASE = PASSPHRASE
bridge.DUPLICATE_SECONDS = 2


def post(port, payload, raw=None):
    data = raw if raw is not None else json.dumps(payload).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/webhook", data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        threading.Thread(target=bridge.worker, daemon=True).start()
        cls.server = bridge.ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        fake.sent.clear()
        fake.positions.clear()
        fake.account_mode = fake.ACCOUNT_TRADE_MODE_DEMO
        bridge.recent.clear()
        bridge.state["connected"] = True

    def wait(self):
        bridge.orders.join()

    def alert(self, **kw):
        base = {"passphrase": PASSPHRASE, "action": "buy", "symbol": "FX:USDJPY", "lots": 0.01}
        base.update(kw)
        return base

    def test_buy_places_order_with_sl_tp(self):
        status, body = post(self.port, self.alert(sl_points=300, tp_points=600))
        self.assertEqual((status, body["status"]), (200, "accepted"))
        self.wait()
        self.assertEqual(len(fake.sent), 1)
        o = fake.sent[0]
        self.assertEqual((o["symbol"], o["type"], o["volume"], o["price"]), ("USDJPY", 0, 0.01, 150.020))
        self.assertAlmostEqual(o["sl"], 149.720)
        self.assertAlmostEqual(o["tp"], 150.620)
        self.assertEqual(o["type_filling"], fake.ORDER_FILLING_IOC)  # chose the accepted filling mode
        self.assertEqual(o["magic"], bridge.MAGIC)

    def test_wrong_passphrase_is_rejected(self):
        status, _ = post(self.port, self.alert(passphrase="wrong"))
        self.assertEqual(status, 401)
        self.wait()
        self.assertEqual(fake.sent, [])

    def test_invalid_json_and_bad_values(self):
        self.assertEqual(post(self.port, None, raw=b"BUY USDJPY")[0], 400)
        self.assertEqual(post(self.port, self.alert(action="hold"))[0], 400)
        self.assertEqual(post(self.port, self.alert(lots=5))[0], 400)      # above MAX_LOTS
        self.assertEqual(post(self.port, self.alert(lots="abc"))[0], 400)
        self.wait()
        self.assertEqual(fake.sent, [])

    def test_duplicate_alert_is_ignored(self):
        self.assertEqual(post(self.port, self.alert())[1]["status"], "accepted")
        self.assertEqual(post(self.port, self.alert())[1]["status"], "duplicate ignored")
        self.wait()
        self.assertEqual(len(fake.sent), 1)
        time.sleep(2.1)
        self.assertEqual(post(self.port, self.alert())[1]["status"], "accepted")

    def test_sell_closes_opposite_buy_first(self):
        fake.positions.append(NS(symbol="USDJPY", magic=bridge.MAGIC, type=0, volume=0.02, ticket=77))
        fake.positions.append(NS(symbol="USDJPY", magic=999, type=0, volume=1.0, ticket=88))  # not ours
        post(self.port, self.alert(action="sell"))
        self.wait()
        self.assertEqual(len(fake.sent), 2)
        self.assertEqual((fake.sent[0]["position"], fake.sent[0]["type"], fake.sent[0]["volume"]), (77, 1, 0.02))
        self.assertNotIn("position", fake.sent[1])
        self.assertEqual(fake.sent[1]["type"], 1)

    def test_close_only_closes_own_positions(self):
        fake.positions.append(NS(symbol="USDJPY", magic=bridge.MAGIC, type=1, volume=0.01, ticket=5))
        fake.positions.append(NS(symbol="USDJPY", magic=999, type=1, volume=1.0, ticket=6))
        post(self.port, self.alert(action="close"))
        self.wait()
        self.assertEqual([o["position"] for o in fake.sent], [5])

    def test_symbol_suffix_and_unknown_symbol(self):
        bridge.SYMBOL_SUFFIX = "m"
        fake.known_symbols.add("EURUSDm")
        try:
            post(self.port, self.alert(symbol="OANDA:EURUSD"))
            self.wait()
            self.assertEqual(fake.sent[0]["symbol"], "EURUSDm")
            fake.sent.clear()
            post(self.port, self.alert(symbol="NOTREAL"))
            self.wait()
            self.assertEqual(fake.sent, [])  # logged as not found, no order
        finally:
            bridge.SYMBOL_SUFFIX = ""

    def test_real_account_blocked_when_demo_only(self):
        bridge.state["connected"] = False
        fake.account_mode = fake.ACCOUNT_TRADE_MODE_REAL
        post(self.port, self.alert())
        self.wait()
        self.assertEqual(fake.sent, [])

    def test_market_position_values(self):
        fake.positions.append(NS(symbol="USDJPY", magic=bridge.MAGIC, type=0, volume=0.01, ticket=9))
        post(self.port, self.alert(action="flat"))          # strategy exit -> close, not a new short
        self.wait()
        self.assertEqual([o.get("position") for o in fake.sent], [9])
        fake.sent.clear(); fake.positions.clear(); bridge.recent.clear()
        post(self.port, self.alert(action="short"))
        self.wait()
        self.assertEqual((len(fake.sent), fake.sent[0]["type"]), (1, fake.ORDER_TYPE_SELL))

    def test_health(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=5) as r:
            body = json.loads(r.read())
        self.assertEqual(body["status"], "ok")

    def test_reply_is_fast(self):
        start = time.monotonic()
        post(self.port, self.alert(action="close", symbol="EURUSD"))
        self.assertLess(time.monotonic() - start, 1.0)  # TradingView allows 3 seconds
        self.wait()


if __name__ == "__main__":
    unittest.main()
