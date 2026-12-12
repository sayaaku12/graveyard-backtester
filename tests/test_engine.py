"""Hand-computed fixtures. Expected values below are derived by arithmetic
in the comments, not by running the engine."""
import unittest

from graveyard.data import select_pool
from graveyard.engine import Costs, run_backtest
from graveyard.pipeline import run_all
from graveyard.strategies import STRATEGIES, dca, momentum_breakout


def bars_from_closes(closes, opens=None):
    opens = opens or closes
    return [{"ts": 1_700_000_000 + i * 86_400, "o": opens[i],
             "h": max(opens[i], closes[i]), "l": min(opens[i], closes[i]),
             "c": closes[i], "v": 1000.0} for i in range(len(closes))]


NO_COST = Costs(fee_bps=0, base_slippage_bps=0, reserve_usd=None)


class TestHandComputed(unittest.TestCase):
    def test_buy_hold_no_costs(self):
        # $1000 at $100 = 10 units; liquidate at $121 = $1210 (+21%).
        bars = bars_from_closes([100, 110, 121])
        r = run_backtest(bars, [(-1, "all_in", 0)], "bh", {}, 1000, NO_COST)
        self.assertAlmostEqual(r.final_equity, 1210.0, places=6)
        self.assertAlmostEqual(r.metrics["total_return_pct"], 21.0, places=4)
        self.assertEqual(r.metrics["max_drawdown_pct"], 0.0)
        self.assertEqual(r.metrics["win_rate_pct"], 100.0)

    def test_fees_and_slippage(self):
        # fee 1%, slippage 1%, no impact. Buy $1000 @ open 100:
        #   fee $10, exec price 101, units = 990/101 = 9.801980...
        # Liquidate @ close 121: spot value 9.80198*121 = 1186.0396
        #   exec 119.79, gross 1174.1792, fee 11.7418, proceeds 1162.4374
        bars = bars_from_closes([100, 110, 121])
        costs = Costs(fee_bps=100, base_slippage_bps=100, reserve_usd=None)
        r = run_backtest(bars, [(-1, "all_in", 0)], "bh", {}, 1000, costs)
        self.assertAlmostEqual(r.final_equity, 1162.4374, places=3)
        self.assertAlmostEqual(r.fees_paid, 10 + 11.7418, places=3)
        # slippage $: buy 990 - 9.80198*100 = 9.802; sell 1186.0396-1174.1792=11.860
        self.assertAlmostEqual(r.slippage_paid, 9.802 + 11.860, places=2)

    def test_cpmm_impact(self):
        # Reserve $2000 -> quote side $1000. $100 trade => impact 100/1000=10%.
        c = Costs(fee_bps=0, base_slippage_bps=0, reserve_usd=2000)
        self.assertAlmostEqual(c.slippage_fraction(100), 0.10, places=9)
        # $1000 trade into same pool: raw impact 100%, capped at 90%.
        self.assertEqual(c.slippage_fraction(1000), 0.90)
        # Deep pool: $1000 into $14M reserve => ~0.014% impact.
        deep = Costs(fee_bps=0, base_slippage_bps=0, reserve_usd=14_000_000)
        self.assertAlmostEqual(deep.slippage_fraction(1000), 1000 / 7_000_000,
                               places=9)

    def test_max_drawdown(self):
        # Equity 1000 -> 1200 -> 600 -> 900: max DD = 1 - 600/1200 = 50%.
        bars = bars_from_closes([100, 120, 60, 90])
        r = run_backtest(bars, [(-1, "all_in", 0)], "bh", {}, 1000, NO_COST)
        self.assertAlmostEqual(r.metrics["max_drawdown_pct"], 50.0, places=4)
        self.assertAlmostEqual(r.final_equity, 900.0, places=6)

    def test_win_rate_two_round_trips(self):
        # Trip 1: buy @100 (bar0 open), sell @110 (bar2 open) = win.
        # Trip 2: buy @110 (bar3 open), liquidate @99 = loss. Win rate 50%.
        bars = bars_from_closes([100, 105, 110, 110, 99],
                                opens=[100, 100, 110, 110, 99])
        signals = [(-1, "all_in", 0), (1, "all_out", 0), (2, "all_in", 0)]
        r = run_backtest(bars, signals, "manual", {}, 1000, NO_COST)
        self.assertEqual(r.closed_lots, 2)
        self.assertEqual(r.metrics["win_rate_pct"], 50.0)
        # 1000 -> 1100 -> 1100/110*99 = 990
        self.assertAlmostEqual(r.final_equity, 990.0, places=6)

    def test_no_lookahead_execution(self):
        # Breakout signal at close of bar 20 must fill at bar 21 OPEN (999),
        # never at bar 20's close (the breakout price itself).
        closes = [100.0] * 20 + [101.0, 102.0, 103.0]
        opens = [100.0] * 21 + [999.0, 103.0]
        bars = bars_from_closes(closes, opens)
        for b in bars:
            b["h"] = max(b["h"], 100.0)
            b["l"] = min(b["l"], 100.0)
        bars[20]["h"] = 101.0
        signals = momentum_breakout(bars, lookback=20, exit_lookback=10)
        self.assertEqual(signals[0], (20, "all_in", 0.0))
        r = run_backtest(bars, signals, "mom", {}, 1000, NO_COST)
        self.assertEqual(r.trades[0].ts, bars[21]["ts"])
        self.assertEqual(r.trades[0].price_spot, 999.0)

    def test_dca_slices(self):
        # 10 slices of $100 every 7 bars on flat $50: 20 units, $1000 final.
        bars = bars_from_closes([50.0] * 100)
        signals = dca(bars, every=7, slices=10, capital=1000)
        self.assertEqual(len(signals), 10)
        r = run_backtest(bars, signals, "dca", {}, 1000, NO_COST)
        self.assertAlmostEqual(r.final_equity, 1000.0, places=6)
        self.assertEqual(len([t for t in r.trades if t.side == "buy"]), 10)


class TestPipeline(unittest.TestCase):
    def _series(self, n=200):
        closes, price = [], 100.0
        for i in range(n):  # deterministic wave, no RNG
            price *= 1 + 0.01 * ((i % 17) - 8) / 8
            closes.append(price)
        return bars_from_closes(closes)

    def test_determinism(self):
        bars = self._series()
        a = run_all(bars, costs=Costs(reserve_usd=500_000))
        b = run_all(bars, costs=Costs(reserve_usd=500_000))
        for name in STRATEGIES:
            self.assertEqual(a["full"][name].metrics, b["full"][name].metrics)
            self.assertEqual(a["full"][name].final_equity,
                             b["full"][name].final_equity)

    def test_walk_forward_split_and_grid(self):
        bars = self._series(200)
        run = run_all(bars, costs=Costs(reserve_usd=500_000))
        self.assertEqual(run["split_index"], 120)
        w = run["walk_forward"]["momentum_breakout"]
        self.assertEqual(len(w["out_of_sample"].equity_curve), 80)
        self.assertIn(w["chosen_params"],
                      STRATEGIES["momentum_breakout"][2])
        # All four strategies present in both views.
        self.assertEqual(set(run["full"]), set(STRATEGIES))
        self.assertEqual(set(run["walk_forward"]), set(STRATEGIES))

    def test_costs_always_reduce_equity(self):
        bars = self._series()
        free = run_all(bars, costs=NO_COST)
        costly = run_all(bars, costs=Costs(fee_bps=25, base_slippage_bps=10,
                                           reserve_usd=50_000))
        for name in STRATEGIES:
            if free["full"][name].trades:
                self.assertLess(costly["full"][name].final_equity,
                                free["full"][name].final_equity, name)
                self.assertGreater(costly["full"][name].metrics["total_cost_usd"], 0)


class TestPoolSelection(unittest.TestCase):
    def test_fake_reserve_and_quote_pools_rejected(self):
        mint = "So11111111111111111111111111111111111111112"
        pools = [
            {"pool": "FAKE", "name": "MONERO / SOL", "dex": "raydium-clmm",
             "base_mint": "SomeScamMint", "quote_mint": mint,
             "reserve_usd": 1.8e9, "volume_24h_usd": 6e6,
             "suspicious_reserve": True},
            {"pool": "REAL", "name": "SOL / USDC", "dex": "orca",
             "base_mint": mint, "quote_mint": "EPjF",
             "reserve_usd": 14e6, "volume_24h_usd": 54e6,
             "suspicious_reserve": False},
            {"pool": "THIN", "name": "SOL / XYZ", "dex": "raydium",
             "base_mint": mint, "quote_mint": "XYZ",
             "reserve_usd": 5e4, "volume_24h_usd": 1e3,
             "suspicious_reserve": False},
        ]
        self.assertEqual(select_pool(pools, mint)["pool"], "REAL")


if __name__ == "__main__":
    unittest.main()
