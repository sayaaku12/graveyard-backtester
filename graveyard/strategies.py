"""Long-only spot strategies. Each returns signals [(bar, action, amount)]
where the signal is computed from data up to that bar's close only."""
from __future__ import annotations

import math


def buy_and_hold(bars, capital=1000.0):
    return [(-1, "all_in", 0.0)]


def momentum_breakout(bars, lookback=20, exit_lookback=10, capital=1000.0):
    """Donchian breakout: enter on close above prior `lookback`-bar high,
    exit on close below prior `exit_lookback`-bar low."""
    signals, holding = [], False
    for i, bar in enumerate(bars):
        if not holding and i >= lookback:
            prior_high = max(b["h"] for b in bars[i - lookback:i])
            if bar["c"] > prior_high:
                signals.append((i, "all_in", 0.0))
                holding = True
        elif holding and i >= exit_lookback:
            prior_low = min(b["l"] for b in bars[i - exit_lookback:i])
            if bar["c"] < prior_low:
                signals.append((i, "all_out", 0.0))
                holding = False
    return signals


def mean_reversion(bars, window=20, entry_z=-1.5, exit_z=0.0, capital=1000.0):
    """Buy when close is `entry_z` standard deviations below its SMA,
    sell when z-score recovers above `exit_z`."""
    signals, holding = [], False
    closes = [b["c"] for b in bars]
    for i in range(len(bars)):
        if i + 1 < window:
            continue
        w = closes[i + 1 - window:i + 1]
        mean = sum(w) / window
        var = sum((x - mean) ** 2 for x in w) / window
        std = math.sqrt(var)
        if std == 0:
            continue
        z = (closes[i] - mean) / std
        if not holding and z < entry_z:
            signals.append((i, "all_in", 0.0))
            holding = True
        elif holding and z > exit_z:
            signals.append((i, "all_out", 0.0))
            holding = False
    return signals


def dca(bars, every=7, slices=10, capital=1000.0):
    """Invest capital/slices every `every` bars, starting at bar 0 open.
    Never sells until the engine's final liquidation."""
    signals = []
    slice_usd = capital / slices
    bar = -1
    for _ in range(slices):
        if bar + 1 >= len(bars):
            break
        signals.append((bar, "buy_usd", slice_usd))
        bar += every
    return signals


# name -> (function, default params, walk-forward grid or None)
STRATEGIES = {
    "buy_and_hold": (buy_and_hold, {}, None),
    "momentum_breakout": (
        momentum_breakout,
        {"lookback": 20, "exit_lookback": 10},
        [{"lookback": lb, "exit_lookback": max(5, lb // 2)} for lb in (10, 20, 30, 50)],
    ),
    "mean_reversion": (
        mean_reversion,
        {"window": 20, "entry_z": -1.5, "exit_z": 0.0},
        [{"window": w, "entry_z": z, "exit_z": 0.0}
         for w in (10, 20, 30) for z in (-1.0, -1.5, -2.0)],
    ),
    "dca": (dca, {"every": 7, "slices": 10}, None),
}
