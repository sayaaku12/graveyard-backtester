# 🪦 Graveyard Backtester

**Solana DEX strategy backtester that includes the dead pools.**

Most backtesters quietly test only on tokens that survived — so every strategy
looks smarter than it is. Graveyard backtests on real Solana pool history from
CoinGecko's onchain data (GeckoTerminal), **dead and illiquid pools included**,
with pool fees and price-impact slippage charged on every trade and printed
next to every result. If a strategy loses to buy-and-hold, the report says so
in the first paragraph. Risk visibility is the product; profit is not promised.

Built for the CoinGecko **Long Tail** hackathon, **Trading & Financial Markets**
track. Owner: Yuyuu.

## Quick start (no install, no API key)

Requires Python 3.10+. Standard library only — nothing to pip install.

```bash
git clone <this-repo> && cd graveyard-backtester

# The demo set: liquid SOL/USDC, memecoin BONK/USDC, dead LIBRA/SOL
python3 -m graveyard demo

# Any token by mint (deepest legitimate pool is selected for you)
python3 -m graveyard backtest --token DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263

# Any pool directly, hourly bars, smaller size, custom costs
python3 -m graveyard backtest --pool Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE \
    --timeframe hour --aggregate 4 --capital 250 --fee-bps 25 --slippage-bps 10

# Inspect pool selection (and the fake-liquidity pools it rejects)
python3 -m graveyard pools --token So11111111111111111111111111111111111111112

python3 -m unittest discover -s tests   # 11 hand-computed fixture tests
```

Each run prints a terminal table and writes a self-contained HTML report
(inline SVG charts, no CDN, works offline) plus full JSON (metrics, equity
curves, every trade) to `reports/`. Recorded demo reports are committed in
`reports/` so judges can inspect output without network access.

## What it does

- **Strategies** (long-only spot): momentum breakout (Donchian), mean
  reversion (z-score), DCA, and a buy-and-hold benchmark on every run.
- **No lookahead**: signals computed at bar close, filled at next bar open.
  Final positions are force-liquidated at the last close *with costs* —
  final equity is a liquidation value, not mark-to-market.
- **Explicit cost model**: pool fee (default 25 bps) + base slippage
  (10 bps) + constant-product price impact `trade_usd / (reserve_usd/2)`
  (exact for CPMM pools, labelled approximation for concentrated liquidity).
  Fees and slippage paid are reported in dollars per strategy.
- **Walk-forward**: parameters are grid-selected on the first 60% of bars
  only, then judged on the untouched last 40%. In-sample and out-of-sample
  results are shown side by side; believe the out-of-sample column.
- **Metrics**: total return, CAGR, max drawdown, Sharpe, Sortino, win rate,
  trade count, fees/slippage paid, market exposure.
- **Position-size warning**: if your capital is >1% of pool reserve, the
  report warns that price impact dominates — sizing is part of the answer.
- **Anti-scam pool selection**: naive "deepest pool" picking is exploitable.
  Observed live: fake `MONERO / SOL` pools claiming **$1.8B reserve** vs the
  real SOL/USDC pool at ~$14M. Graveyard requires the token to be the pool's
  *base* asset and flags pools whose reserve dwarfs their turnover.

## How CoinGecko API is used

CoinGecko onchain data is the core data layer — without it there is no
backtest:

| Need | Endpoint |
|---|---|
| Pool discovery for a token | `GET /networks/solana/tokens/{mint}/pools` |
| Pool detail (reserve, volume, DEX, created) | `GET /networks/solana/pools/{pool}` |
| OHLCV history (the backtest input) | `GET /networks/solana/pools/{pool}/ohlcv/{minute\|hour\|day}` |
| Search by name/symbol | `GET /search/pools?query=…&network=solana` |

- **Keyless by default** via GeckoTerminal (`api.geckoterminal.com/api/v2`),
  CoinGecko's onchain data product — judges can run it with zero signup.
- **With a key**, the identical paths are served from CoinGecko API:
  set `COINGECKO_API_KEY` (Demo key → `api.coingecko.com/api/v3/onchain`,
  header `x-cg-demo-api-key`; `COINGECKO_PLAN=pro` → Analyst/Pro key on
  `pro-api.coingecko.com`, header `x-cg-pro-api-key`). See `.env.example`.
  The source actually used is recorded in every report — fallbacks are
  labelled, never silent.
- Responses are cached locally (`.cache/`, 1h TTL) to respect keyless rate
  limits; requests are throttled and 429 `Retry-After` is honoured.

## Solana integration

- Pool/token resolution is Solana-native (base/quote mints, DEX, pool age).
- Every run verifies the pool account and base mint **on Solana mainnet**
  via public RPC (`api.mainnet-beta.solana.com`, override with
  `SOLANA_RPC_URL`): account existence, owner program, mint decimals,
  supply, mint/freeze authorities. Identifiers are printed in the report.
  If RPC is unreachable the report says `unverified` — it never guesses.
- Read-only: no wallet, no signing, no orders. Ever.

## Honest limits

- Keyless OHLCV history is ~6 months of daily bars (183 bars at demo time);
  a pool that died before the window still shows its corpse (reserve/volume),
  but not its full collapse. An Analyst key deepens history.
- Price impact uses the pool's **current** reserve (no keyless historical
  reserve series), so impact on old trades of a since-drained pool is
  understated — stated in every report.
- OHLCV bars hide intra-bar path; stops/limits are not modelled.
- One pool ≠ the token's whole market; routing across pools is out of scope.
- Sharpe/Sortino are annualised from bar returns; on short windows they are
  noisy and labelled as such by the walk-forward split.

## Layout

```
graveyard/   engine.py (costs+backtest) · strategies.py · data.py (CoinGecko/RPC)
             pipeline.py (walk-forward) · report.py (HTML/SVG) · cli.py
tests/       hand-computed fixtures (fees, slippage, drawdown, no-lookahead…)
reports/     recorded demo reports (HTML + JSON)
DEMO.md      ≤3-minute demo script    measurement.md   measured numbers
```

Data provided by CoinGecko · Onchain data via GeckoTerminal
(coingecko.com/en/api). Backtesting tool only — not financial advice.
MIT license.
