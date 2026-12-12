# Measurement — Graveyard Backtester

Measured 2026-12-11 (WIB), Python 3.12, keyless (GeckoTerminal + public
Solana RPC). Two rounds: round 1 built + live demo; round 2 added the
position-size warning, pool-selection evidence, and fresh-clone test.

## Correctness

- **Unit tests: 11/11 pass** (`python3 -m unittest discover -s tests`, 0.06s).
  Hand-computed fixtures: buy-and-hold $1000→$1210 (+21%); fee+slippage case
  $1162.44 with fees $21.74 / slippage $21.66 derived by arithmetic in the
  test comments; CPMM impact ($100 into $2k reserve = 10.0% exactly);
  max drawdown 50% fixture; win-rate 50% two-round-trip fixture; DCA slices;
  **no-lookahead test** (breakout signal fills at next bar's open, proven
  with a planted $999 open); determinism (identical metrics across runs);
  costs always reduce equity; fake-reserve pool selection rejected.
- **Fresh-clone test**: clean copy (no cache), zero install (stdlib only),
  tests 11/11 in 0.25s wall, live `demo --no-cache` **12.0s wall** for
  3 pools × (pool detail + 183 daily OHLCV bars + 2 Solana RPC verifications
  + 4 strategies full-period + walk-forward grids). Metrics identical to the
  recorded run — deterministic given the same bars.
- Cached demo rerun: 4.7s. HTML reports ~30KB, 3 inline SVG charts,
  **0 external references** (works offline).

## Live results (recorded run, $1,000/strategy, 183 daily bars, fee 25bps +
## base slippage 10bps + CPMM impact)

| Pool | Buy-hold | Momentum | Mean-rev | DCA | Note |
|---|---|---|---|---|---|
| SOL/USDC Orca ($14.0M reserve) | −15.44% (DD 53.8%) | **−4.55%** (DD 18.8%) | −36.40% | −23.19% | momentum cut drawdown ~2/3 |
| BONK/USDC Meteora ($188k) | −59.16% | **0.00%** (never triggered) | −48.78% | −46.41% | sitting out was the trade |
| LIBRA/SOL Raydium ($2,730, dead) | −87.37% | −84.56% | −95.70% | −77.19% | slippage alone $437 (BH) to $1,506 (mean-rev churn) on $1k |

Walk-forward out-of-sample (params chosen on first 60% only): SOL momentum
0.00% vs buy-hold −52.44%; BONK momentum 0.00% vs −48.48%; LIBRA all
strategies −68% to −79% — **no strategy saves you in a dead pool, and the
report says so**. Mean-reversion underperformed buy-and-hold on SOL and
LIBRA full-period; reported honestly, not tuned away.

## Pool-selection evidence (live)

`pools --token So111…1112` lists fake `MONERO / SOL` pools claiming
$0.90–1.82B reserve (token as quote asset; one flagged suspicious-reserve)
above the real SOL/USDC pool (~$14M). Selection requires base-asset match +
suspicious-reserve exclusion → picks the real pool. Unit-tested fixture
mirrors this exact case.

## Solana verification

All 3 demo pools + base mints verified on mainnet via
`api.mainnet-beta.solana.com` (`getAccountInfo`): status `verified`,
owner programs, decimals, supply, mint/freeze authorities in JSON reports.

## Known limits (also in README/reports)

- Keyless history ≈183 daily bars (~6 months); LIBRA's original collapse
  predates the window — the corpse (reserve $2,730, vol24 $209, −87% in
  window) is still in the set. Analyst key would deepen history.
- Impact uses current reserve (no keyless historical reserve series):
  understates past impact for since-drained pools; overstates it if the
  pool was deeper when the trade would have happened. Labelled everywhere.
- Annualised Sharpe on ~73-bar out-of-sample windows is noisy (e.g. −5.25);
  shown with the split so judges can discount it.
