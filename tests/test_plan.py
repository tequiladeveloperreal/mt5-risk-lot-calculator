import random
import unittest

from risklot import SymbolSpec, calculate_lot, size_position

# Illustrative gold-like spec. ALWAYS read the real values from your broker.
GOLD = SymbolSpec(tick_size=0.01, tick_value=1.0, volume_min=0.01, volume_max=100.0, volume_step=0.01)


class TestSizePosition(unittest.TestCase):
    def test_buy_includes_spread(self):
        # buy enters at ask 2650.30, stop 2645.00 -> distance 5.30 = 530 ticks. Risk 100 -> 0.188 -> 0.18
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD)
        self.assertEqual(p.entry, 2650.30)
        self.assertAlmostEqual(p.stop_distance, 5.30)
        self.assertEqual(p.lot, 0.18)
        self.assertAlmostEqual(p.risk_actual, 95.40)
        self.assertLessEqual(p.risk_actual, p.risk_target)

    def test_naive_calculation_from_bid_over_risks(self):
        # The v0.1 calculator measured from the bid and would pick 0.20 lot,
        # which really loses 0.20 * 530 = 106 > 100. v0.2 must not do that.
        naive = calculate_lot(50_000, 0.20, 2650.00, 2645.00, GOLD)
        self.assertEqual(naive.lot, 0.20)
        real_loss_of_naive = naive.lot * 530
        self.assertGreater(real_loss_of_naive, 100)
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD)
        self.assertLess(p.lot, naive.lot)

    def test_sell_enters_at_bid(self):
        # sell enters at bid 2650.00, stop triggers when ask hits 2655.00 -> 5.00 = 500 ticks -> 0.20
        p = size_position(50_000, 0.20, "sell", 2650.00, 2650.30, 2655.00, GOLD)
        self.assertEqual(p.entry, 2650.00)
        self.assertAlmostEqual(p.stop_distance, 5.00)
        self.assertEqual(p.lot, 0.20)

    def test_commission_shrinks_lot(self):
        base = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD)
        com = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD, commission_per_lot=7.0)
        self.assertAlmostEqual(com.loss_per_lot, 537.0)
        self.assertLessEqual(com.lot, base.lot)

    def test_slippage_adds_to_loss(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD, slippage_ticks=10)
        self.assertAlmostEqual(p.loss_per_lot, 540.0)

    def test_take_profit_net_rr_and_breakeven(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD, take_profit=2660.00)
        # win: 2660.00 - 2650.30 = 9.70 = 970 ticks; loss: 530 ticks
        self.assertAlmostEqual(p.profit_per_lot, 970.0)
        self.assertAlmostEqual(p.net_rr, 970 / 530)
        self.assertAlmostEqual(p.breakeven_win_rate, 530 / 1500 * 100)

    def test_costs_reduce_profit(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD,
                          take_profit=2660.00, commission_per_lot=7.0, slippage_ticks=10)
        self.assertAlmostEqual(p.profit_per_lot, 970 - 7 - 10)

    def test_tp_that_does_not_cover_costs_warns(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD,
                          take_profit=2650.35, commission_per_lot=7.0)
        self.assertIsNone(p.net_rr)
        self.assertTrue(any("take profit" in w for w in p.warnings))

    def test_tick_value_profit_used_for_take_profit(self):
        spec = SymbolSpec(0.01, 1.0, 0.01, 100.0, 0.01, tick_value_profit=1.1)
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, spec, take_profit=2660.00)
        self.assertAlmostEqual(p.profit_per_lot, 970 * 1.1)
        self.assertAlmostEqual(p.loss_per_lot, 530.0)

    def test_wide_spread_warning(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2649.00, GOLD)
        self.assertGreater(p.spread_pct_of_stop, 10)
        self.assertTrue(any("spread" in w for w in p.warnings))

    def test_normal_spread_no_warning(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD)
        self.assertEqual(p.warnings, [])

    def test_margin_caps_lot(self):
        # 1000 * 0.8 / 5000 = 0.16 lot allowed by margin, below the 0.18 risk lot
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD,
                          free_margin=1000, margin_per_lot=5000)
        self.assertEqual(p.lot, 0.16)
        self.assertIn("limited_by_margin", p.notes)

    def test_margin_not_binding(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD,
                          free_margin=100_000, margin_per_lot=2000)
        self.assertEqual(p.lot, 0.18)
        self.assertNotIn("limited_by_margin", p.notes)

    def test_margin_too_small_for_min_lot(self):
        p = size_position(50_000, 0.20, "buy", 2650.00, 2650.30, 2645.00, GOLD,
                          free_margin=10, margin_per_lot=5000)
        self.assertEqual(p.lot, 0.0)
        self.assertTrue(any("margin" in n for n in p.notes))

    def test_below_minimum_returns_zero(self):
        p = size_position(1_000, 0.10, "buy", 2650.00, 2650.30, 2600.00, GOLD)
        self.assertEqual(p.lot, 0.0)
        self.assertEqual(p.risk_actual, 0.0)
        self.assertTrue(any("below_volume_min" in n for n in p.notes))

    def test_volume_max_cap(self):
        spec = SymbolSpec(0.01, 1.0, 0.01, 1.0, 0.01)
        p = size_position(1_000_000, 1.0, "buy", 2650.00, 2650.30, 2649.00, spec)
        self.assertEqual(p.lot, 1.0)
        self.assertIn("capped_at_volume_max", p.notes)

    def test_invalid_inputs(self):
        bad = [
            dict(side="long"),
            dict(side="buy", stop=2651.00),                      # stop above bid on a buy
            dict(side="sell", stop=2649.00),                     # stop below ask on a sell
            dict(side="buy", take_profit=2650.10),               # tp below ask on a buy
            dict(side="sell", take_profit=2651.00),              # tp above bid on a sell
            dict(side="buy", bid=2651.00, ask=2650.00),          # ask < bid
            dict(side="buy", free_margin=1000),                  # margin pair incomplete
            dict(side="buy", commission_per_lot=-1),
            dict(side="buy", risk_pct=0),
            dict(side="buy", balance=0),
        ]
        for over in bad:
            kw = dict(balance=50_000, risk_pct=0.2, side="buy", bid=2650.00, ask=2650.30, stop=2645.00, spec=GOLD)
            kw.update(over)
            with self.subTest(over=over):
                with self.assertRaises(ValueError):
                    size_position(**kw)

    def test_planned_loss_never_exceeds_target(self):
        rnd = random.Random(7)
        for _ in range(1000):
            bid = rnd.uniform(1000, 3000)
            spread = rnd.choice([0.0, 0.1, 0.3, 0.8])
            side = rnd.choice(["buy", "sell"])
            dist = rnd.uniform(0.5, 30)
            stop = bid - dist if side == "buy" else bid + spread + dist
            p = size_position(rnd.uniform(1_000, 200_000), rnd.uniform(0.05, 2.0), side,
                              bid, bid + spread, round(stop, 2), GOLD,
                              commission_per_lot=rnd.choice([0, 3.5, 7]),
                              slippage_ticks=rnd.choice([0, 5, 20]))
            self.assertLessEqual(p.risk_actual, p.risk_target + 1e-9)


if __name__ == "__main__":
    unittest.main()
