import unittest

from risklot import SymbolSpec, calculate_lot

# Illustrative gold-like spec. ALWAYS read the real values from your broker.
GOLD = SymbolSpec(tick_size=0.01, tick_value=1.0, volume_min=0.01, volume_max=100.0, volume_step=0.01)
# Illustrative EURUSD-like spec.
EURUSD = SymbolSpec(tick_size=0.00001, tick_value=1.0, volume_min=0.01, volume_max=100.0, volume_step=0.01)


class TestCalculateLot(unittest.TestCase):
    def test_exact_case(self):
        # 50,000 * 0.20% = 100 risk. Stop 5.00 away = 500 ticks * $1 = $500/lot -> 0.20 lot.
        r = calculate_lot(50_000, 0.20, 2650.00, 2645.00, GOLD)
        self.assertEqual(r.lot, 0.20)
        self.assertAlmostEqual(r.risk_actual, 100.0)
        self.assertIsNone(r.reason)

    def test_rounds_down_never_up(self):
        # raw lot = 0.2857..., must become 0.28 and the risk must stay under target
        r = calculate_lot(50_000, 0.20, 2650.00, 2646.50, GOLD)
        self.assertEqual(r.lot, 0.28)
        self.assertLessEqual(r.risk_actual, r.risk_target)

    def test_below_minimum_returns_zero_not_min_lot(self):
        # raw lot ~ 0.002 -> must NOT be bumped up to 0.01
        r = calculate_lot(1_000, 0.10, 2650.00, 2600.00, GOLD)
        self.assertEqual(r.lot, 0.0)
        self.assertIn("below_volume_min", r.reason)
        self.assertEqual(r.risk_actual, 0.0)

    def test_short_trade_same_as_long(self):
        long_ = calculate_lot(50_000, 0.25, 2650.00, 2645.00, GOLD)
        short = calculate_lot(50_000, 0.25, 2650.00, 2655.00, GOLD)
        self.assertEqual(long_.lot, short.lot)

    def test_cap_at_volume_max(self):
        spec = SymbolSpec(0.01, 1.0, 0.01, 1.0, 0.01)
        r = calculate_lot(1_000_000, 1.0, 2650.00, 2649.00, spec)
        self.assertEqual(r.lot, 1.0)
        self.assertEqual(r.reason, "capped_at_volume_max")

    def test_eurusd(self):
        # 10,000 * 0.5% = 50. 20 pips = 200 ticks of 0.00001*... use 0.0020 = 200 ticks -> $200/lot -> 0.25
        r = calculate_lot(10_000, 0.5, 1.10000, 1.09800, EURUSD)
        self.assertEqual(r.lot, 0.25)

    def test_step_of_0_1(self):
        spec = SymbolSpec(0.01, 1.0, 0.1, 100.0, 0.1)
        r = calculate_lot(50_000, 0.20, 2650.00, 2646.50, spec)  # raw 0.2857 -> 0.2
        self.assertEqual(r.lot, 0.2)

    def test_float_noise_does_not_lose_a_step(self):
        # 0.1 + 0.2 style float traps: result must still be the exact 0.30
        spec = SymbolSpec(0.01, 1.0, 0.01, 100.0, 0.01)
        r = calculate_lot(60_000, 0.50, 2650.00, 2640.00, spec)  # 300 / 1000 = 0.30 exactly
        self.assertEqual(r.lot, 0.30)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            calculate_lot(0, 1, 1.0, 0.9, GOLD)
        with self.assertRaises(ValueError):
            calculate_lot(1000, 0, 1.0, 0.9, GOLD)
        with self.assertRaises(ValueError):
            calculate_lot(1000, 1, 1.0, 1.0, GOLD)
        with self.assertRaises(ValueError):
            calculate_lot(1000, 101, 1.0, 0.9, GOLD)
        with self.assertRaises(ValueError):
            calculate_lot(1000, 1, 1.0, 0.9, SymbolSpec(0, 1, 0.01, 1, 0.01))


if __name__ == "__main__":
    unittest.main()
