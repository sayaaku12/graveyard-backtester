"""Run all strategies full-period + walk-forward (in-sample param selection,
out-of-sample evaluation). Params are chosen ONLY on the first 60% of bars;
the last 40% is untouched until evaluation."""
from __future__ import annotations

from .engine import Costs, run_backtest
from .strategies import STRATEGIES

BAR_SECONDS = {"minute": 60, "hour": 3600, "day": 86_400}


def _run(name, bars, params, capital, costs, bar_seconds):
    fn = STRATEGIES[name][0]
    signals = fn(bars, capital=capital, **params)
    return run_backtest(bars, signals, name, params, capital, costs, bar_seconds)


def run_all(bars, capital=1000.0, costs: Costs | None = None,
            timeframe="day", aggregate=1, split=0.6) -> dict:
    costs = costs or Costs()
    bar_seconds = BAR_SECONDS[timeframe] * aggregate
    full, walk = {}, {}
    cut = int(len(bars) * split)
    in_bars, out_bars = bars[:cut], bars[cut:]
    for name, (_, defaults, grid) in STRATEGIES.items():
        full[name] = _run(name, bars, defaults, capital, costs, bar_seconds)
        if grid and len(in_bars) >= 60 and len(out_bars) >= 30:
            scored = []
            for params in grid:
                r = _run(name, in_bars, params, capital, costs, bar_seconds)
                # Require at least one closed lot; rank by Sharpe, then return.
                key = (r.closed_lots > 0, r.metrics["sharpe_annualized"],
                       r.metrics["total_return_pct"])
                scored.append((key, params, r))
            scored.sort(key=lambda x: x[0], reverse=True)
            _, best_params, best_in = scored[0]
            out_res = _run(name, out_bars, best_params, capital, costs, bar_seconds)
            walk[name] = {"chosen_params": best_params,
                          "in_sample": best_in, "out_of_sample": out_res,
                          "grid_size": len(grid)}
        elif len(in_bars) >= 30 and len(out_bars) >= 30:
            walk[name] = {"chosen_params": defaults,
                          "in_sample": _run(name, in_bars, defaults, capital,
                                            costs, bar_seconds),
                          "out_of_sample": _run(name, out_bars, defaults, capital,
                                                costs, bar_seconds),
                          "grid_size": 0}
    return {"full": full, "walk_forward": walk, "split_index": cut,
            "bar_seconds": bar_seconds}


def result_to_dict(res) -> dict:
    return {
        "strategy": res.strategy, "params": res.params,
        "capital_usd": res.capital, "metrics": res.metrics,
        "equity_curve": [round(v, 4) for v in res.equity_curve],
        "timestamps": res.timestamps,
        "trades": [{"ts": t.ts, "side": t.side, "price_spot": t.price_spot,
                    "price_exec": t.price_exec, "units": t.units,
                    "notional_usd": round(t.notional_usd, 4),
                    "fee_usd": round(t.fee_usd, 4),
                    "slippage_usd": round(t.slippage_usd, 4),
                    "pnl_usd": round(t.pnl_usd, 4) if t.pnl_usd is not None else None}
                   for t in res.trades],
    }
