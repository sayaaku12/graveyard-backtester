"""CLI: python3 -m graveyard {backtest|demo|pools} ..."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import data
from .engine import Costs
from .pipeline import result_to_dict, run_all
from .report import render_html

# Demo set: one liquid, one memecoin, one dead — chosen live 2026-12-11 and
# re-resolved on every run (pool detail + OHLCV + RPC are fetched fresh).
DEMO_SET = [
    ("liquid-sol-usdc", "Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE",
     "SOL/USDC (Orca) — liquid major"),
    ("memecoin-bonk-usdc", "31p1hptjhFo6ZD8oBqkfutNXQKGGPyi7YcEAfsyKW777",
     "BONK/USDC (Meteora) — memecoin"),
    ("dead-libra-sol", "DywR4cjNLhPy1dV9tBShpCbXoAAq3LN3Wajj9Gw64co9",
     "LIBRA/SOL (Raydium) — collapsed/dead, kept to kill survivorship bias"),
]


def _print_table(run: dict) -> None:
    print(f"{'strategy':<20} {'return':>10} {'final $':>10} {'maxDD':>8} "
          f"{'Sharpe':>7} {'win%':>6} {'trades':>6} {'fees $':>8} {'slip $':>8}")
    for name, res in run["full"].items():
        m = res.metrics
        win = f"{m['win_rate_pct']:.0f}" if m["win_rate_pct"] is not None else "-"
        print(f"{name:<20} {m['total_return_pct']:>9.2f}% {m['final_equity_usd']:>10.2f} "
              f"{m['max_drawdown_pct']:>7.2f}% {m['sharpe_annualized']:>7.2f} "
              f"{win:>6} {m['trades']:>6} {m['fees_paid_usd']:>8.2f} "
              f"{m['slippage_paid_usd']:>8.2f}")
    print("\nwalk-forward (params picked in-sample, judged out-of-sample):")
    for name, w in run["walk_forward"].items():
        o = w["out_of_sample"].metrics
        print(f"  {name:<20} params={w['chosen_params']}  "
              f"OOS return {o['total_return_pct']:+.2f}%  Sharpe "
              f"{o['sharpe_annualized']:.2f}  maxDD {o['max_drawdown_pct']:.2f}%")


def backtest_pool(pool_addr: str, args, label: str = "") -> dict:
    pool, source = data.pool_detail(pool_addr, use_cache=not args.no_cache)
    if label:
        pool["selection_note"] = label
    bars, meta, source = data.ohlcv(pool_addr, args.timeframe, args.aggregate,
                                    args.limit, use_cache=not args.no_cache)
    if len(bars) < 30:
        raise RuntimeError(f"only {len(bars)} bars returned for {pool_addr}; "
                           "try a smaller timeframe/aggregate")
    onchain = data.verify_onchain(pool_addr, pool["base_mint"])
    costs = Costs(fee_bps=args.fee_bps, base_slippage_bps=args.slippage_bps,
                  reserve_usd=pool["reserve_usd"])
    run = run_all(bars, capital=args.capital, costs=costs,
                  timeframe=args.timeframe, aggregate=args.aggregate)
    ctx = {"pool": pool, "bars": bars, "run": run, "onchain": onchain,
           "costs": costs, "capital": args.capital, "timeframe": args.timeframe,
           "aggregate": args.aggregate, "source": source,
           "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    slug = label.split(" ")[0] if label else pool_addr[:8]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{slug}.html"
    json_path = out_dir / f"{slug}.json"
    html_path.write_text(render_html(ctx))
    payload = {
        "pool": pool, "onchain_verification": onchain, "data_source": source,
        "fetched_at": ctx["fetched_at"], "timeframe": args.timeframe,
        "aggregate": args.aggregate, "bars": len(bars),
        "bar_range_utc": [dt.datetime.fromtimestamp(bars[0]["ts"], dt.timezone.utc).isoformat(),
                          dt.datetime.fromtimestamp(bars[-1]["ts"], dt.timezone.utc).isoformat()],
        "cost_model": costs.describe(), "capital_usd": args.capital,
        "full_period": {n: result_to_dict(r) for n, r in run["full"].items()},
        "walk_forward": {n: {"chosen_params": w["chosen_params"],
                             "grid_size": w["grid_size"],
                             "in_sample": result_to_dict(w["in_sample"]),
                             "out_of_sample": result_to_dict(w["out_of_sample"])}
                         for n, w in run["walk_forward"].items()},
        "attribution": "Data provided by CoinGecko · Onchain data via GeckoTerminal",
    }
    json_path.write_text(json.dumps(payload, indent=2))
    print(f"\n=== {pool['name']}  ({pool['dex']})  reserve ${pool['reserve_usd']:,.0f}  "
          f"vol24 ${pool['volume_24h_usd']:,.0f} ===")
    print(f"pool {pool_addr}\nbase mint {pool['base_mint']}\n"
          f"{len(bars)} {args.timeframe} bars · source: {source} · "
          f"RPC: {onchain['status']}")
    size_pct = 100 * args.capital / max(pool['reserve_usd'], 1)
    if size_pct > 1:
        print(f"WARNING: ${args.capital:,.0f} is {size_pct:.1f}% of pool reserve "
              "— price impact will dominate")
    print(f"costs: fee {args.fee_bps}bps + slippage {args.slippage_bps}bps + "
          f"CPMM impact vs ${pool['reserve_usd']:,.0f} reserve\n")
    _print_table(run)
    print(f"\nreport: {html_path}  ·  data: {json_path}")
    return payload


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="graveyard",
                                 description="Solana DEX backtester incl. dead pools")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--timeframe", choices=["minute", "hour", "day"], default="day")
        p.add_argument("--aggregate", type=int, default=1)
        p.add_argument("--limit", type=int, default=1000)
        p.add_argument("--capital", type=float, default=1000.0)
        p.add_argument("--fee-bps", type=float, default=25.0)
        p.add_argument("--slippage-bps", type=float, default=10.0)
        p.add_argument("--out", default="reports")
        p.add_argument("--no-cache", action="store_true")

    bt = sub.add_parser("backtest", help="backtest one pool/token")
    bt.add_argument("--pool", help="pool address")
    bt.add_argument("--token", help="token mint (deepest base-token pool is picked)")
    bt.add_argument("--query", help="search pools by name/symbol, pick deepest clean match")
    common(bt)

    dm = sub.add_parser("demo", help="liquid + memecoin + dead pool demo set")
    common(dm)

    pl = sub.add_parser("pools", help="list pools for a token mint")
    pl.add_argument("--token", required=True)
    pl.add_argument("--no-cache", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "pools":
            pools, source = data.token_pools(args.token, use_cache=not args.no_cache)
            print(f"source: {source}")
            for p in sorted(pools, key=lambda x: -x["reserve_usd"]):
                flag = "  ⚠ SUSPICIOUS RESERVE" if p["suspicious_reserve"] else ""
                base = "base" if p["base_mint"] == args.token else "quote"
                print(f"{p['name']:<24} {p['dex']:<14} reserve ${p['reserve_usd']:>14,.0f} "
                      f"vol24 ${p['volume_24h_usd']:>12,.0f} token-as-{base} "
                      f"{p['pool']}{flag}")
            chosen = data.select_pool(pools, args.token)
            print(f"\nselected: {chosen['name']} {chosen['pool']} "
                  f"({chosen['selection_note']})")
        elif args.cmd == "demo":
            for slug, pool_addr, label in DEMO_SET:
                backtest_pool(pool_addr, args, label=f"{slug} — {label}")
        else:
            if args.pool:
                backtest_pool(args.pool, args)
            elif args.token:
                pools, _ = data.token_pools(args.token, use_cache=not args.no_cache)
                chosen = data.select_pool(pools, args.token)
                backtest_pool(chosen["pool"], args,
                              label=f"{chosen['pool'][:8]} — {chosen['selection_note']}")
            elif args.query:
                pools, _ = data.search_pools(args.query, use_cache=not args.no_cache)
                clean = [p for p in pools if not p["suspicious_reserve"]
                         and p["reserve_usd"] > 0]
                if not clean:
                    raise RuntimeError(f"no clean pools match {args.query!r}")
                chosen = max(clean, key=lambda p: p["reserve_usd"])
                backtest_pool(chosen["pool"], args,
                              label=f"{chosen['pool'][:8]} — search '{args.query}', "
                                    "deepest non-suspicious match")
            else:
                ap.error("backtest needs --pool, --token or --query")
    except (RuntimeError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
