"""Deterministic backtest engine with explicit fee + slippage costs.

Execution semantics (no lookahead):
  * A strategy emits signals at the CLOSE of bar i.
  * Signals execute at the OPEN of bar i+1 (signal index -1 executes at bar 0 open).
  * Any position still open after the last bar is force-liquidated at the last
    close, paying the same fee + slippage model. Final equity is therefore a
    liquidation value, never a mark-to-market fantasy.

Cost model (printed in every report):
  * fee: fee_bps of notional, charged on every buy and every sell.
  * slippage: base_slippage_bps plus constant-product price impact.
    For a CPMM pool with quote reserve X (= reserve_usd / 2), buying with
    `trade_usd` of quote gives an average price of spot * (1 + trade_usd / X),
    so impact fraction = trade_usd / (reserve_usd / 2). This is exact for a
    constant-product pool before fees; for concentrated-liquidity pools it is
    an approximation and is labelled as such in reports.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Costs:
    fee_bps: float = 25.0            # Raydium AMM v4 default pool fee
    base_slippage_bps: float = 10.0  # spread / latency allowance
    reserve_usd: float | None = None  # current pool reserve; impact proxy

    def slippage_fraction(self, trade_usd: float) -> float:
        slip = self.base_slippage_bps / 10_000.0
        if self.reserve_usd and self.reserve_usd > 0:
            slip += trade_usd / (self.reserve_usd / 2.0)
        return min(slip, 0.90)

    def describe(self) -> dict:
        return {
            "fee_bps": self.fee_bps,
            "base_slippage_bps": self.base_slippage_bps,
            "reserve_usd_used_for_impact": self.reserve_usd,
            "impact_model": "CPMM exact: impact = trade_usd / (reserve_usd/2); "
                            "approximation for concentrated-liquidity pools. "
                            "Reserve is the pool's CURRENT reserve (historical "
                            "reserve series is not available keyless), so impact "
                            "on old trades of a since-drained pool is understated.",
            "execution": "signal at close of bar i, fill at open of bar i+1; "
                         "final position force-liquidated at last close with costs",
        }


@dataclass
class Trade:
    ts: int
    side: str            # "buy" | "sell"
    price_spot: float    # bar open (or last close for liquidation)
    price_exec: float    # after slippage
    units: float
    notional_usd: float
    fee_usd: float
    slippage_usd: float
    pnl_usd: float | None = None  # sells only, vs lot cost basis


@dataclass
class Result:
    strategy: str
    params: dict
    capital: float
    final_equity: float
    equity_curve: list[float]        # per-bar close equity, MTM
    timestamps: list[int]
    trades: list[Trade] = field(default_factory=list)
    fees_paid: float = 0.0
    slippage_paid: float = 0.0
    closed_lots: int = 0
    winning_lots: int = 0
    bars_held: int = 0
    metrics: dict = field(default_factory=dict)


def _metrics(res: Result, bar_seconds: float) -> dict:
    eq = [res.capital] + res.equity_curve
    # Replace final MTM point with liquidation value for return math.
    eq[-1] = res.final_equity
    total_return = res.final_equity / res.capital - 1.0
    peak, max_dd = eq[0], 0.0
    for v in eq:
        peak = max(peak, v)
        if peak > 0:
            max_dd = max(max_dd, 1.0 - v / peak)
    rets = [eq[i] / eq[i - 1] - 1.0 for i in range(1, len(eq)) if eq[i - 1] > 0]
    bars_per_year = 365.25 * 86_400 / bar_seconds if bar_seconds > 0 else 365.25
    sharpe = sortino = 0.0
    if len(rets) >= 2:
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
        std = math.sqrt(var)
        if std > 0:
            sharpe = mean / std * math.sqrt(bars_per_year)
        downside = [min(r, 0.0) for r in rets]
        dvar = sum(d * d for d in downside) / len(rets)
        if dvar > 0:
            sortino = mean / math.sqrt(dvar) * math.sqrt(bars_per_year)
    years = len(res.equity_curve) * bar_seconds / (365.25 * 86_400) if bar_seconds else 0
    cagr = None
    if years > 0.05 and res.final_equity > 0:
        cagr = (res.final_equity / res.capital) ** (1.0 / years) - 1.0
    n_bars = max(len(res.equity_curve), 1)
    return {
        "total_return_pct": round(total_return * 100, 4),
        "final_equity_usd": round(res.final_equity, 4),
        "cagr_pct": round(cagr * 100, 4) if cagr is not None else None,
        "max_drawdown_pct": round(max_dd * 100, 4),
        "sharpe_annualized": round(sharpe, 4),
        "sortino_annualized": round(sortino, 4),
        "win_rate_pct": round(100.0 * res.winning_lots / res.closed_lots, 2)
                        if res.closed_lots else None,
        "closed_lots": res.closed_lots,
        "trades": len(res.trades),
        "fees_paid_usd": round(res.fees_paid, 4),
        "slippage_paid_usd": round(res.slippage_paid, 4),
        "total_cost_usd": round(res.fees_paid + res.slippage_paid, 4),
        "exposure_pct": round(100.0 * res.bars_held / n_bars, 2),
    }


def run_backtest(bars: list[dict], signals: list[tuple[int, str, float]],
                 strategy: str, params: dict, capital: float = 1000.0,
                 costs: Costs | None = None, bar_seconds: float = 86_400) -> Result:
    """bars: [{ts,o,h,l,c,v}] ascending. signals: [(signal_bar, action, amount)]
    action in {"all_in", "all_out", "buy_usd"}; amount used by buy_usd only."""
    costs = costs or Costs()
    fee = costs.fee_bps / 10_000.0
    # execution bar -> list of (action, amount)
    schedule: dict[int, list[tuple[str, float]]] = {}
    for sig_bar, action, amount in signals:
        exec_bar = sig_bar + 1
        if 0 <= exec_bar < len(bars):
            schedule.setdefault(exec_bar, []).append((action, amount))

    cash, units = capital, 0.0
    lots: list[list[float]] = []  # [units, cost_basis_usd]
    res = Result(strategy, params, capital, capital, [], [b["ts"] for b in bars])

    def buy(spend: float, price: float, ts: int) -> None:
        nonlocal cash, units
        spend = min(spend, cash)
        if spend <= 1e-9 or price <= 0:
            return
        slip = costs.slippage_fraction(spend)
        exec_price = price * (1.0 + slip)
        fee_usd = spend * fee
        got = (spend - fee_usd) / exec_price
        slip_usd = (spend - fee_usd) - got * price
        cash -= spend
        units += got
        lots.append([got, spend])
        res.fees_paid += fee_usd
        res.slippage_paid += slip_usd
        res.trades.append(Trade(ts, "buy", price, exec_price, got, spend,
                                fee_usd, slip_usd))

    def sell_all(price: float, ts: int) -> None:
        nonlocal cash, units
        if units <= 1e-12 or price <= 0:
            return
        spot_value = units * price
        slip = costs.slippage_fraction(spot_value)
        exec_price = price * (1.0 - slip)
        gross = units * exec_price
        fee_usd = gross * fee
        proceeds = gross - fee_usd
        slip_usd = spot_value - gross
        # Allocate proceeds across lots pro-rata for win-rate accounting.
        for lot_units, basis in lots:
            share = lot_units / units if units else 0
            pnl = proceeds * share - basis
            res.closed_lots += 1
            if pnl > 0:
                res.winning_lots += 1
        total_basis = sum(b for _, b in lots)
        res.trades.append(Trade(ts, "sell", price, exec_price, units, spot_value,
                                fee_usd, slip_usd, pnl_usd=proceeds - total_basis))
        res.fees_paid += fee_usd
        res.slippage_paid += slip_usd
        cash += proceeds
        units = 0.0
        lots.clear()

    for i, bar in enumerate(bars):
        for action, amount in schedule.get(i, []):
            if action == "all_in":
                buy(cash, bar["o"], bar["ts"])
            elif action == "buy_usd":
                buy(amount, bar["o"], bar["ts"])
            elif action == "all_out":
                sell_all(bar["o"], bar["ts"])
            else:
                raise ValueError(f"unknown action {action!r}")
        if units > 0:
            res.bars_held += 1
        res.equity_curve.append(cash + units * bar["c"])

    if bars and units > 0:
        sell_all(bars[-1]["c"], bars[-1]["ts"])  # force-liquidate, costs apply
    res.final_equity = cash
    res.metrics = _metrics(res, bar_seconds)
    return res
