"""Data layer: CoinGecko onchain (GeckoTerminal keyless primary) + Solana RPC.

Keyless path uses api.geckoterminal.com (CoinGecko's onchain data product).
If COINGECKO_API_KEY is set, the same paths are served from api.coingecko.com
(Demo key) or pro-api.coingecko.com (COINGECKO_PLAN=pro, e.g. the hackathon
Analyst key). Responses are shape-identical; the source actually used is
recorded in every report. Nothing is fabricated: failures raise or are
labelled "unverified".
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GT_BASE = "https://api.geckoterminal.com/api/v2"
CG_DEMO_BASE = "https://api.coingecko.com/api/v3/onchain"
CG_PRO_BASE = "https://pro-api.coingecko.com/api/v3/onchain"
RPC_URL = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
CACHE_DIR = Path(os.environ.get("GRAVEYARD_CACHE", ".cache"))
_last_call = 0.0


def _source() -> tuple[str, dict, str]:
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    if key and os.environ.get("COINGECKO_PLAN", "").lower() == "pro":
        return CG_PRO_BASE, {"x-cg-pro-api-key": key}, "CoinGecko API (Pro/Analyst key)"
    if key:
        return CG_DEMO_BASE, {"x-cg-demo-api-key": key}, "CoinGecko API (Demo key)"
    return GT_BASE, {}, "GeckoTerminal keyless (CoinGecko onchain data)"


def _throttle(min_gap: float = 1.2) -> None:
    """Keyless limits are ~5-30 calls/min shared; stay polite."""
    global _last_call
    wait = _last_call + min_gap - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_call = time.time()


def _get_json(url: str, headers: dict, retries: int = 3) -> dict:
    last_err: Exception | None = None
    for attempt in range(retries):
        _throttle()
        req = urllib.request.Request(url, headers={
            "Accept": "application/json;version=20230302",
            "User-Agent": "graveyard-backtester/0.1 (Long Tail hackathon)",
            **headers,
        })
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 429:
                retry_after = min(int(e.headers.get("Retry-After", "15")), 60)
                time.sleep(retry_after)
                continue
            if e.code in (401, 403) and "coingecko.com" in url:
                raise RuntimeError(
                    f"CoinGecko key rejected (HTTP {e.code}). Unset "
                    "COINGECKO_API_KEY to use the keyless GeckoTerminal path."
                ) from e
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"request failed after {retries} tries: {url} ({last_err})")


def _cached_get(path: str, ttl: int = 3600, use_cache: bool = True) -> tuple[dict, str]:
    base, headers, source = _source()
    url = base + path
    cache_file = CACHE_DIR / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
    if use_cache and cache_file.exists() and time.time() - cache_file.stat().st_mtime < ttl:
        return json.loads(cache_file.read_text()), source + " [cached]"
    data = _get_json(url, headers)
    if use_cache:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data))
    return data, source


def _pool_summary(p: dict) -> dict:
    a = p.get("attributes", {})
    rel = p.get("relationships", {})

    def rel_id(name):
        rid = rel.get(name, {}).get("data", {}).get("id", "")
        return rid.split("_", 1)[1] if "_" in rid else rid

    reserve = float(a.get("reserve_in_usd") or 0)
    vol24 = float((a.get("volume_usd") or {}).get("h24") or 0)
    return {
        "pool": a.get("address"),
        "name": a.get("name"),
        "dex": rel.get("dex", {}).get("data", {}).get("id"),
        "base_mint": rel_id("base_token"),
        "quote_mint": rel_id("quote_token"),
        "reserve_usd": reserve,
        "volume_24h_usd": vol24,
        "pool_created_at": a.get("pool_created_at"),
        "base_price_usd": float(a.get("base_token_price_usd") or 0),
        # Fake-liquidity tell: enormous reserve, near-zero turnover.
        "suspicious_reserve": reserve > 1_000_000 and vol24 / max(reserve, 1) < 0.001,
    }


def token_pools(mint: str, use_cache: bool = True) -> tuple[list[dict], str]:
    data, source = _cached_get(f"/networks/solana/tokens/{mint}/pools?page=1",
                               use_cache=use_cache)
    return [_pool_summary(p) for p in data.get("data", [])], source


def select_pool(pools: list[dict], mint: str) -> dict:
    """Pick the deepest pool where the token is the BASE asset.

    Naive max-reserve selection is exploitable: pools where the token is only
    the quote asset, and wash/fake-reserve pools, can dwarf the real pool
    (observed live: fake 'MONERO / SOL' pools claiming $1.8B reserve vs the
    real SOL/USDC pool at ~$14M). Both are filtered/flagged here.
    """
    base_pools = [p for p in pools if p["base_mint"] == mint and p["reserve_usd"] > 0]
    if not base_pools:
        raise RuntimeError(f"no pool found with {mint} as base token")
    clean = [p for p in base_pools if not p["suspicious_reserve"]]
    chosen = max(clean or base_pools, key=lambda p: p["reserve_usd"])
    chosen = dict(chosen)
    chosen["selection_note"] = (
        f"deepest of {len(base_pools)} base-token pools; "
        f"{sum(1 for p in pools if p['suspicious_reserve'])} suspicious-reserve "
        "pool(s) excluded/flagged"
    )
    return chosen


def pool_detail(pool: str, use_cache: bool = True) -> tuple[dict, str]:
    data, source = _cached_get(f"/networks/solana/pools/{pool}", use_cache=use_cache)
    return _pool_summary(data["data"]), source


def search_pools(query: str, use_cache: bool = True) -> tuple[list[dict], str]:
    q = urllib.parse.quote(query)
    data, source = _cached_get(f"/search/pools?query={q}&network=solana",
                               use_cache=use_cache)
    return [_pool_summary(p) for p in data.get("data", [])], source


def ohlcv(pool: str, timeframe: str = "day", aggregate: int = 1,
          limit: int = 1000, use_cache: bool = True) -> tuple[list[dict], dict, str]:
    path = (f"/networks/solana/pools/{pool}/ohlcv/{timeframe}"
            f"?aggregate={aggregate}&limit={limit}&currency=usd")
    data, source = _cached_get(path, use_cache=use_cache)
    raw = data["data"]["attributes"]["ohlcv_list"]
    bars = [{"ts": int(r[0]), "o": float(r[1]), "h": float(r[2]),
             "l": float(r[3]), "c": float(r[4]), "v": float(r[5])}
            for r in raw if float(r[4]) > 0]
    bars.sort(key=lambda b: b["ts"])
    # De-duplicate timestamps, keep last.
    dedup = {b["ts"]: b for b in bars}
    bars = [dedup[ts] for ts in sorted(dedup)]
    return bars, data.get("meta", {}), source


def rpc(method: str, params: list) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params}).encode()
    req = urllib.request.Request(RPC_URL, data=body, headers={
        "Content-Type": "application/json",
        "User-Agent": "graveyard-backtester/0.1",
    })
    with urllib.request.urlopen(req, timeout=25) as resp:
        out = json.load(resp)
    if "error" in out:
        raise RuntimeError(f"RPC {method} error: {out['error']}")
    return out["result"]


def verify_onchain(pool: str, mint: str) -> dict:
    """Verify pool + mint exist on Solana mainnet via public RPC.
    Fail-soft: returns labelled unverified status instead of crashing."""
    out = {"rpc": RPC_URL, "pool_exists": None, "pool_owner_program": None,
           "mint_exists": None, "mint_owner_program": None, "decimals": None,
           "supply_ui": None, "mint_authority": None, "freeze_authority": None,
           "status": "unverified"}
    try:
        p = rpc("getAccountInfo", [pool, {"encoding": "base64",
                                          "commitment": "confirmed"}])
        out["pool_exists"] = p.get("value") is not None
        if p.get("value"):
            out["pool_owner_program"] = p["value"].get("owner")
        m = rpc("getAccountInfo", [mint, {"encoding": "jsonParsed",
                                          "commitment": "confirmed"}])
        out["mint_exists"] = m.get("value") is not None
        if m.get("value"):
            out["mint_owner_program"] = m["value"].get("owner")
            info = (m["value"].get("data", {}).get("parsed", {}) or {}).get("info", {})
            if info:
                out["decimals"] = info.get("decimals")
                supply = info.get("supply")
                if supply is not None and info.get("decimals") is not None:
                    out["supply_ui"] = int(supply) / 10 ** int(info["decimals"])
                out["mint_authority"] = info.get("mintAuthority")
                out["freeze_authority"] = info.get("freezeAuthority")
        out["status"] = "verified" if out["pool_exists"] and out["mint_exists"] \
            else "NOT FOUND ONCHAIN"
    except Exception as e:  # RPC down / rate-limited: label, don't fabricate
        out["status"] = f"unverified (RPC error: {e})"
    return out
