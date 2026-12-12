# Demo script (≤180 seconds)

Recorded fallback reports live in `reports/` — if the network dies on camera,
open `reports/dead-libra-sol.html` and narrate from there. Numbers below are
from the recorded run (2026-12-11); live numbers will differ slightly.

## 0:00–0:20 — The problem
"Every backtester tests on tokens that survived, so every strategy looks
smart. Graveyard includes the dead pools, charges real fees and slippage,
and tells you when you lose to buy-and-hold."

## 0:20–0:50 — One command, three pools
```bash
python3 -m graveyard demo
```
Liquid SOL/USDC, memecoin BONK/USDC, dead LIBRA/SOL — keyless, no install
(Python stdlib only). Point at the terminal table: return, max drawdown,
Sharpe, win rate, **fees and slippage in dollars** per strategy.

## 0:50–1:30 — The dead pool (the point of the product)
Open `reports/dead-libra-sol.html`:
- Banner: every strategy lost; buy-and-hold **−87%**; slippage alone **$437**
  on a $1,000 position because the pool reserve is ~$2,730.
- Warning: "$1,000 is 36.6% of this pool's reserve — price impact dominates."
  That's a sizing answer a trader/LP actually needs.
- Walk-forward table: parameters picked in-sample, judged out-of-sample.

## 1:30–2:10 — Honesty checks
- BONK report: momentum never triggered — **0% vs buy-and-hold −59%**.
  Sitting out is a result, and it's shown, not hidden.
- SOL report: momentum −4.6% vs buy-and-hold −15.4%, mean-reversion −36% —
  worse than holding, printed in red, first paragraph.

## 2:10–2:40 — CoinGecko + Solana under the hood
```bash
python3 -m graveyard pools --token So11111111111111111111111111111111111111112
```
Show the fake `MONERO / SOL` pools claiming $1.8B reserve that naive
deepest-pool selection would pick — and that Graveyard rejects (token must
be base asset; suspicious reserve flagged). Mention: OHLCV + pool data from
CoinGecko onchain/GeckoTerminal keyless, same paths switch to CoinGecko API
with a Demo/Analyst key; pool + mint verified on Solana mainnet via public
RPC, identifiers in every report.

## 2:40–3:00 — Close
"Numbers right, risk visible, dead pools included. That's the backtester
we'd trust with size." Show `python3 -m unittest discover -s tests` → 11/11
hand-computed fixtures if time remains.
