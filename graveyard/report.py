"""Self-contained HTML report: inline SVG charts, no CDN, no JS dependency."""
from __future__ import annotations

import datetime as dt
import html

COLORS = {"buy_and_hold": "#8b949e", "momentum_breakout": "#3fb950",
          "mean_reversion": "#58a6ff", "dca": "#d29922"}


def _fmt_pct(v):
    return "—" if v is None else f"{v:+.2f}%"


def _svg_lines(series: dict[str, list[float]], width=920, height=300,
               log=False, title="") -> str:
    all_vals = [v for s in series.values() for v in s if v > 0]
    if not all_vals:
        return "<p>no data</p>"
    import math
    tf = (lambda v: math.log10(max(v, 1e-9))) if log else (lambda v: v)
    lo, hi = min(tf(v) for v in all_vals), max(tf(v) for v in all_vals)
    if hi == lo:
        hi = lo + 1
    pad = 8
    paths = []
    for name, vals in series.items():
        if len(vals) < 2:
            continue
        pts = []
        for i, v in enumerate(vals):
            x = pad + i / (len(vals) - 1) * (width - 2 * pad)
            y = height - pad - (tf(v) - lo) / (hi - lo) * (height - 2 * pad)
            pts.append(f"{x:.1f},{y:.1f}")
        paths.append(f'<polyline fill="none" stroke="{COLORS.get(name, "#fff")}" '
                     f'stroke-width="1.6" points="{" ".join(pts)}"/>')
    legend = " ".join(
        f'<span style="color:{COLORS.get(n, "#fff")}">■ {html.escape(n)}</span>'
        for n in series)
    return (f'<div class="chart"><div class="ctitle">{html.escape(title)} '
            f'<span class="legend">{legend}</span></div>'
            f'<svg viewBox="0 0 {width} {height}" width="100%">'
            f'{"".join(paths)}</svg></div>')


def _metrics_table(results: dict, heading: str) -> str:
    rows = []
    for name, res in results.items():
        m = res.metrics
        cls = "pos" if m["total_return_pct"] >= 0 else "neg"
        rows.append(
            f"<tr><td>{html.escape(name)}</td>"
            f'<td class="{cls}">{_fmt_pct(m["total_return_pct"])}</td>'
            f"<td>${m['final_equity_usd']:,.2f}</td>"
            f"<td>-{m['max_drawdown_pct']:.2f}%</td>"
            f"<td>{m['sharpe_annualized']:.2f}</td>"
            f"<td>{m['sortino_annualized']:.2f}</td>"
            f"<td>{_fmt_pct(m['win_rate_pct']) if m['win_rate_pct'] is not None else '—'}</td>"
            f"<td>{m['trades']}</td>"
            f"<td>${m['fees_paid_usd']:,.2f}</td>"
            f"<td>${m['slippage_paid_usd']:,.2f}</td>"
            f"<td>{m['exposure_pct']:.0f}%</td></tr>")
    return (f"<h2>{html.escape(heading)}</h2><table><tr><th>strategy</th>"
            "<th>return</th><th>final equity</th><th>max DD</th><th>Sharpe</th>"
            "<th>Sortino</th><th>win rate</th><th>trades</th><th>fees</th>"
            f"<th>slippage</th><th>exposure</th></tr>{''.join(rows)}</table>")


def render_html(ctx: dict) -> str:
    pool, bars, run = ctx["pool"], ctx["bars"], ctx["run"]
    full, walk = run["full"], run["walk_forward"]
    bh = full["buy_and_hold"].metrics["total_return_pct"]
    best_name = max(full, key=lambda n: full[n].metrics["total_return_pct"])
    best = full[best_name].metrics["total_return_pct"]
    price_first, price_last = bars[0]["c"], bars[-1]["c"]
    price_max = max(b["h"] for b in bars)
    from_peak = (price_last / price_max - 1) * 100 if price_max else 0
    dead = pool["reserve_usd"] < 10_000 or from_peak < -90
    d0 = dt.datetime.fromtimestamp(bars[0]["ts"], dt.timezone.utc).date()
    d1 = dt.datetime.fromtimestamp(bars[-1]["ts"], dt.timezone.utc).date()
    verdict = (
        f"Best full-period result: <b>{html.escape(best_name)}</b> "
        f"{_fmt_pct(best)} vs buy-and-hold {_fmt_pct(bh)} — after fees and "
        f"slippage. " +
        ("Every strategy lost money on this pool. That is the point of "
         "including dead pools: a backtester that only shows survivors lies."
         if best < 0 else
         "Past performance on one pool is not evidence of an edge; see the "
         "out-of-sample table below."))
    equity_series = {n: r.equity_curve for n, r in full.items()}
    dd_series = {}
    for n, r in full.items():
        peak, dd = r.capital, []
        for v in r.equity_curve:
            peak = max(peak, v)
            dd.append(100 * (1 - v / peak) if peak else 0)
        dd_series[n] = [100 - x for x in dd]  # plotted as % of peak retained
    walk_rows = []
    for name, w in walk.items():
        i, o = w["in_sample"].metrics, w["out_of_sample"].metrics
        walk_rows.append(
            f"<tr><td>{html.escape(name)}</td>"
            f"<td>{html.escape(str(w['chosen_params']))}</td>"
            f"<td>{_fmt_pct(i['total_return_pct'])} (Sharpe {i['sharpe_annualized']:.2f})</td>"
            f"<td>{_fmt_pct(o['total_return_pct'])} (Sharpe {o['sharpe_annualized']:.2f}, "
            f"max DD -{o['max_drawdown_pct']:.1f}%)</td>"
            f"<td>${o['total_cost_usd']:,.2f}</td></tr>")
    trade_rows = []
    for name, res in full.items():
        for t in res.trades[:60]:
            when = dt.datetime.fromtimestamp(t.ts, dt.timezone.utc).strftime("%Y-%m-%d")
            pnl = f"${t.pnl_usd:,.2f}" if t.pnl_usd is not None else ""
            trade_rows.append(
                f"<tr><td>{html.escape(name)}</td><td>{when}</td><td>{t.side}</td>"
                f"<td>{t.price_spot:.8g}</td><td>{t.price_exec:.8g}</td>"
                f"<td>${t.notional_usd:,.2f}</td><td>${t.fee_usd:,.2f}</td>"
                f"<td>${t.slippage_usd:,.2f}</td><td>{pnl}</td></tr>")
    oc = ctx["onchain"]
    cost = ctx["costs"].describe()
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Graveyard Backtester — {html.escape(str(pool['name']))}</title>
<style>
body{{background:#0d1117;color:#e6edf3;font-family:ui-monospace,Menlo,monospace;
margin:0;padding:28px;max-width:980px;margin:auto;line-height:1.5}}
h1{{font-size:24px}} h2{{font-size:17px;margin-top:30px;color:#f0f6fc}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid #30363d;padding:6px 8px;text-align:right}}
th:first-child,td:first-child{{text-align:left}} th{{background:#161b22}}
.pos{{color:#3fb950}} .neg{{color:#f85149}}
.banner{{border:1px solid #d29922;background:#2a2110;padding:14px;border-radius:8px}}
.dead{{border-color:#f85149;background:#2a1010}}
.box{{border:1px solid #30363d;background:#161b22;padding:14px;border-radius:8px;font-size:13px}}
.chart{{margin:18px 0}} .ctitle{{font-size:13px;margin-bottom:6px}}
.legend span{{margin-left:10px}} code{{color:#79c0ff;word-break:break-all}}
footer{{color:#8b949e;font-size:12px;margin-top:36px}}
</style></head><body>
<h1>🪦 Graveyard Backtester — {html.escape(str(pool['name']))}</h1>
<p>Solana DEX strategy backtest <b>including dead pools</b> (no survivorship bias).
{d0} → {d1} · {len(bars)} {html.escape(ctx['timeframe'])} bars (aggregate {ctx['aggregate']}) ·
capital ${ctx['capital']:,.0f} per strategy.</p>
<div class="banner {'dead' if dead else ''}">{verdict}
<br>Price: {price_first:.8g} → {price_last:.8g} USD ({_fmt_pct((price_last/price_first-1)*100)}),
{from_peak:.1f}% from in-window peak. Pool reserve now ${pool['reserve_usd']:,.0f},
24h volume ${pool['volume_24h_usd']:,.0f}.{' <b>This pool is dead/illiquid — kept in the set on purpose.</b>' if dead else ''}
<br>Position size: ${ctx['capital']:,.0f} is {100*ctx['capital']/max(pool['reserve_usd'],1):.2f}% of this pool's reserve
{'— <b>oversized: price impact dominates every result below; size down or pick a deeper pool.</b>' if ctx['capital']/max(pool['reserve_usd'],1) > 0.01 else '— impact is negligible at this size.'}</div>
{_svg_lines(equity_series, log=True, title="Equity curve (USD, log scale, mark-to-market; final = liquidation value)")}
{_svg_lines(dd_series, title="Drawdown: % of peak equity retained (100 = at peak)")}
{_svg_lines({'buy_and_hold': [b['c'] for b in bars]}, log=True, title="Pool price (USD, log scale)")}
{_metrics_table(full, "Full period — default parameters, costs included")}
<h2>Walk-forward: parameters chosen in-sample (first 60%), judged out-of-sample (last 40%)</h2>
<table><tr><th>strategy</th><th>chosen params</th><th>in-sample</th>
<th>out-of-sample</th><th>OOS costs</th></tr>{''.join(walk_rows)}</table>
<p style="font-size:13px">In-sample winners routinely decay out-of-sample. If the
out-of-sample column is worse, believe the out-of-sample column.</p>
<h2>Cost model (applied to every trade above)</h2>
<div class="box">Pool fee <b>{cost['fee_bps']} bps</b> · base slippage
<b>{cost['base_slippage_bps']} bps</b> · price impact: {html.escape(cost['impact_model'])}
<br>Execution: {html.escape(cost['execution'])}.
<br>Reserve used for impact: ${pool['reserve_usd']:,.0f} (current). A $1,000 trade
into this pool pays ≈{ctx['costs'].slippage_fraction(1000)*100:.2f}% slippage before fees.</div>
<h2>Pool &amp; onchain identifiers</h2>
<div class="box">
Pool: <code>{html.escape(str(pool['pool']))}</code> ({html.escape(str(pool['dex']))},
created {html.escape(str(pool['pool_created_at']))})<br>
Base mint: <code>{html.escape(str(pool['base_mint']))}</code><br>
Quote mint: <code>{html.escape(str(pool['quote_mint']))}</code><br>
Selection: {html.escape(str(pool.get('selection_note', 'explicit pool address')))}<br>
Solana RPC verification ({html.escape(oc['rpc'])}): <b>{html.escape(oc['status'])}</b> ·
pool owner program <code>{html.escape(str(oc['pool_owner_program']))}</code> ·
mint decimals {oc['decimals']} · supply {oc['supply_ui']} ·
mint authority <code>{html.escape(str(oc['mint_authority']))}</code> ·
freeze authority <code>{html.escape(str(oc['freeze_authority']))}</code><br>
Data source: {html.escape(ctx['source'])} · fetched {html.escape(ctx['fetched_at'])}</div>
<h2>Trade log (first 60 per strategy; full log in JSON)</h2>
<table><tr><th>strategy</th><th>date</th><th>side</th><th>spot</th><th>exec</th>
<th>notional</th><th>fee</th><th>slippage</th><th>round-trip PnL</th></tr>
{''.join(trade_rows)}</table>
<footer>Data provided by CoinGecko · Onchain data via GeckoTerminal
(coingecko.com/en/api). Backtest only — not financial advice, no orders placed.
Limits: OHLCV bars hide intra-bar path; current-reserve impact proxy; one pool ≠
the token's whole market; strategies are long-only spot.</footer>
</body></html>"""
