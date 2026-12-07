import contextlib
import io
import json
import unittest
from types import SimpleNamespace

from risklot.cli import main
from risklot.mt5_helper import fetch_market_state


class FakeMT5:
    """Mimics the parts of the MetaTrader5 module the helper uses."""

    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    DEAL_TYPE_BUY = 0
    DEAL_TYPE_SELL = 1
    DEAL_TYPE_BALANCE = 2
    DEAL_ENTRY_IN = 0
    DEAL_ENTRY_OUT = 1
    DEAL_ENTRY_OUT_BY = 3

    def __init__(self, ok=True, symbol_known=True, quote=True, margin=2000.0, profit_scale=1.0, deals=None):
        self.ok, self.symbol_known, self.quote, self.margin = ok, symbol_known, quote, margin
        self.profit_scale, self.deals = profit_scale, deals
        self.shutdown_called = False

    def order_calc_profit(self, action, symbol, volume, price_open, price_close):
        return -(abs(price_close - price_open) / 0.01) * volume * self.profit_scale

    def history_deals_get(self, start, end):
        return self.deals

    def initialize(self):
        return self.ok

    def shutdown(self):
        self.shutdown_called = True

    def last_error(self):
        return (-1, "fake error")

    def symbol_info(self, symbol):
        if not self.symbol_known:
            return None
        return SimpleNamespace(visible=True, trade_tick_size=0.01, trade_tick_value=1.0,
                               trade_tick_value_loss=1.0, trade_tick_value_profit=1.0,
                               volume_min=0.01, volume_max=100.0, volume_step=0.01)

    def symbol_select(self, symbol, enable):
        return True

    def symbol_info_tick(self, symbol):
        if not self.quote:
            return None
        return SimpleNamespace(bid=2650.00, ask=2650.30, time=1_700_000_000)

    def account_info(self):
        return SimpleNamespace(equity=50_000.0, margin_free=45_000.0)

    def order_calc_margin(self, action, symbol, volume, price):
        return self.margin


def run(argv, mt5=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv, mt5=mt5)
    return code, out.getvalue(), err.getvalue()


class TestFetchMarketState(unittest.TestCase):
    def test_reads_quote_spec_account_and_margin(self):
        fake = FakeMT5()
        st = fetch_market_state("XAUUSD", mt5=fake)
        self.assertEqual((st.bid, st.ask), (2650.00, 2650.30))
        self.assertEqual(st.spec.volume_step, 0.01)
        self.assertEqual(st.equity, 50_000.0)
        self.assertEqual(st.free_margin, 45_000.0)
        self.assertEqual(st.margin_per_lot_buy, 2000.0)
        self.assertTrue(fake.shutdown_called)

    def test_errors_are_clear_and_shutdown_is_called(self):
        for kw, text in [(dict(ok=False), "initialize"), (dict(symbol_known=False), "not found"),
                         (dict(quote=False), "No valid quote")]:
            fake = FakeMT5(**kw)
            with self.subTest(kw=kw):
                with self.assertRaises(RuntimeError) as cm:
                    fetch_market_state("XAUUSD", mt5=fake)
                self.assertIn(text, str(cm.exception))


class TestCli(unittest.TestCase):
    MANUAL = ["--side", "buy", "--risk", "0.20", "--stop", "2645.00", "--balance", "50000",
              "--bid", "2650.00", "--ask", "2650.30", "--tick-size", "0.01", "--tick-value", "1.0"]

    def test_manual_mode(self):
        code, out, _ = run(self.MANUAL)
        self.assertEqual(code, 0)
        self.assertIn("Lot size:          0.18", out)

    def test_json_output(self):
        code, out, _ = run(self.MANUAL + ["--json", "--tp", "2660.00"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["lot"], 0.18)
        self.assertAlmostEqual(data["net_rr"], 970 / 530)

    def test_live_mode_uses_equity_and_margin(self):
        code, out, _ = run(["--side", "sell", "--risk", "0.20", "--stop", "2655.00", "--symbol", "XAUUSD", "--json"],
                           mt5=FakeMT5())
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["lot"], 0.20)   # sell from bid 2650.00, stop 2655.00, equity 50,000

    def test_manual_mode_missing_args(self):
        code, _, err = run(["--side", "buy", "--risk", "0.2", "--stop", "2645"])
        self.assertEqual(code, 2)
        self.assertIn("Manual mode needs", err)

    def test_invalid_stop_returns_error_code(self):
        args = list(self.MANUAL)
        args[args.index("--stop") + 1] = "2655.00"
        code, _, err = run(args)
        self.assertEqual(code, 2)
        self.assertIn("stop must be below", err)

    def test_live_mode_symbol_not_found(self):
        code, _, err = run(["--side", "buy", "--risk", "0.2", "--stop", "2645", "--symbol", "NOPE"],
                           mt5=FakeMT5(symbol_known=False))
        self.assertEqual(code, 2)
        self.assertIn("not found", err)


def deal(position_id, symbol, magic, entry, volume, commission, type_=0):
    return SimpleNamespace(position_id=position_id, symbol=symbol, magic=magic, entry=entry,
                           volume=volume, commission=commission, type=type_)


DEALS = [
    deal(1, "XAUUSD", 111, 0, 0.10, -0.35), deal(1, "XAUUSD", 111, 1, 0.10, -0.35),
    deal(2, "XAUUSD", 111, 0, 0.20, -0.70), deal(2, "XAUUSD", 111, 1, 0.20, -0.70),
    deal(3, "XAUUSD", 111, 0, 0.50, -1.75),                       # still open: must be ignored
    deal(4, "EURUSD", 222, 0, 1.00, -3.50), deal(4, "EURUSD", 222, 1, 1.00, -3.50),
    deal(0, "", 0, 0, 0.0, 0.0, type_=2),                          # balance operation: ignored
]


class TestCommission(unittest.TestCase):
    def test_per_symbol_and_bot(self):
        from risklot.commission import commission_report

        rows = commission_report(FakeMT5(deals=DEALS))
        by = {(r["symbol"], r["magic"]): r for r in rows}
        gold = by[("XAUUSD", 111)]
        self.assertEqual(gold["positions"], 2)
        self.assertAlmostEqual(gold["lots"], 0.30)
        self.assertAlmostEqual(gold["commission_per_lot_round_turn"], 7.0)
        self.assertAlmostEqual(by[("EURUSD", 222)]["commission_per_lot_round_turn"], 7.0)
        self.assertEqual(len(rows), 2)

    def test_filters(self):
        from risklot.commission import commission_report

        self.assertEqual(len(commission_report(FakeMT5(deals=DEALS), symbol="EURUSD")), 1)
        self.assertEqual(len(commission_report(FakeMT5(deals=DEALS), magic=111)), 1)
        self.assertEqual(commission_report(FakeMT5(deals=DEALS), magic=999), [])

    def test_zero_commission_account(self):
        from risklot.commission import commission_report

        free = [deal(1, "XAUUSD", 1, 0, 0.1, 0.0), deal(1, "XAUUSD", 1, 1, 0.1, 0.0)]
        rows = commission_report(FakeMT5(deals=free))
        self.assertEqual(rows[0]["commission_per_lot_round_turn"], 0.0)

    def test_nothing_closed_raises(self):
        from risklot.commission import commission_for_symbol

        with self.assertRaises(RuntimeError):
            commission_for_symbol(FakeMT5(deals=[]), "XAUUSD")

    def test_history_failure(self):
        from risklot.commission import commission_report

        with self.assertRaises(RuntimeError):
            commission_report(FakeMT5(deals=None))

    def test_command_output(self):
        from risklot.commission import main as cmain

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cmain(["--json"], mt5=FakeMT5(deals=DEALS))
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out.getvalue())), 2)


class TestCliCommissionAndCrossCheck(unittest.TestCase):
    LIVE = ["--side", "buy", "--risk", "0.20", "--stop", "2645.00", "--symbol", "XAUUSD", "--json"]

    def test_commission_auto_feeds_the_plan(self):
        code, out, _ = run(self.LIVE + ["--commission-auto", "--magic", "111"], mt5=FakeMT5(deals=DEALS))
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertAlmostEqual(data["loss_per_lot"], 530 + 7.0)

    def test_commission_auto_needs_symbol(self):
        code, _, err = run(["--side", "buy", "--risk", "0.2", "--stop", "2645", "--commission-auto"])
        self.assertEqual(code, 2)
        self.assertIn("needs --symbol", err)

    def test_commission_auto_without_history_is_a_clear_error(self):
        code, _, err = run(self.LIVE + ["--commission-auto"], mt5=FakeMT5(deals=[]))
        self.assertEqual(code, 2)
        self.assertIn("nothing to average", err)

    def test_cross_check_quiet_when_mt5_agrees(self):
        code, out, _ = run(self.LIVE, mt5=FakeMT5())
        self.assertEqual(json.loads(out)["warnings"], [])

    def test_cross_check_warns_when_mt5_disagrees(self):
        code, out, _ = run(self.LIVE, mt5=FakeMT5(profit_scale=1.25))
        warnings = json.loads(out)["warnings"]
        self.assertTrue(any("differs" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
