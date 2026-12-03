"""Collect everything one run needs into a single raw snapshot.

    list      CoinGecko /companies/public_treasury/solana
    raw       entities, purchase history, SOL market, FMP quotes,
              x402 onchain prices of the tokenized shares, wallet balance

The snapshot can be saved (--save-raw) and re-rendered without any network
calls, which is exactly what --demo does with the bundled fixtures.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

from . import coingecko, config, fmp, x402_solana
from .http import SSL_CTX

log = logging.getLogger(__name__)


# ── purchase history cache (refetched at most once per UTC day) ───────────

def _load_tx_cache(path: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("data"), dict) else None
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def _save_tx_cache(path: Path, data: dict[str, Any], day: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".sol_tx-", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"fetched_on": day, "data": data}, f)
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001
        log.warning("could not save tx cache (%s)", e)


def tx_cache_is_fresh(cache: dict[str, Any] | None, today_iso: str, wanted: list[str]) -> bool:
    """Same UTC day AND every wanted company present."""
    return bool(cache) and cache.get("fetched_on") == today_iso and \
        all(eid in (cache.get("data") or {}) for eid in wanted)


async def fetch_transactions_cached(a: dict[str, Any], *, today_iso: str,
                                    path: Path | None = None) -> dict[str, Any]:
    path = path or config.SOL_TREASURY_TX_CACHE
    wanted = list(config.SOL_TREASURY_HOLDERS)
    cache = _load_tx_cache(path)
    if tx_cache_is_fresh(cache, today_iso, wanted):
        log.info("purchase history reused from %s", cache["fetched_on"])
        return cache["data"]
    fresh = await coingecko.fetch_treasury_transactions(wanted, "solana", a)
    merged = dict((cache or {}).get("data") or {})
    merged.update(fresh)   # a company whose refetch failed keeps yesterday's list
    if fresh:
        _save_tx_cache(path, merged, today_iso)
    return merged


# ── onchain prices over x402 (Solana) ───────────────────────────────────────

ONCHAIN_PARAMS = {
    "include_24hr_vol": "true",
    "include_total_reserve_in_usd": "true",
    "include_market_cap": "true",
}


def onchain_request() -> tuple[str, dict[str, str]]:
    """The exact paid request: both mints, comma-separated, in ONE call ($0.005)."""
    mints = ",".join(t["mint"] for t in config.SOL_TOKENIZED_SHARES)
    return config.SOL_ONCHAIN_X402_URL + mints, dict(ONCHAIN_PARAMS)


def _num(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def parse_onchain_prices(body: Any, mints: list[str]) -> dict[str, dict[str, Any]]:
    """CoinGecko onchain simple token price body -> {mint: {price, volume_24h,
    liquidity_usd}}. Address keys are matched case-insensitively."""
    attrs = (((body or {}).get("data") or {}).get("attributes") or {}) if isinstance(body, dict) else {}

    def _pick(block: str, mint: str) -> float | None:
        for k, v in (attrs.get(block) or {}).items():
            if str(k).lower() == mint.lower():
                return _num(v)
        return None

    out: dict[str, dict[str, Any]] = {}
    for m in mints:
        price = _pick("token_prices", m)
        if price is not None:
            out[m] = {"price": price, "volume_24h": _pick("h24_volume_usd", m),
                      "liquidity_usd": _pick("total_reserve_in_usd", m)}
    return out


async def fetch_onchain_prices() -> dict[str, Any] | None:
    """Paid x402 call. None when the key is missing or the call fails."""
    url, params = onchain_request()
    res = await x402_solana.paid_get_json_svm(
        url, private_key=config.X402_SOLANA_PRIVATE_KEY, params=params,
        max_atomic=config.SOL_X402_MAX_ATOMIC,
    )
    if not res:
        return None
    mints = [t["mint"] for t in config.SOL_TOKENIZED_SHARES]
    prices = parse_onchain_prices(res.get("json"), mints)
    pay = res.get("payment") or {}
    amount = _num(pay.get("amount")) or _num(res.get("amount_atomic"))
    log.info("x402: onchain prices for %d/%d tokens, paid %s USDC, tx %s", len(prices), len(mints),
             f"{amount / 1e6:.4f}" if amount else "?", pay.get("transaction") or "n/a")
    return {
        "prices": prices,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "payment": {"transaction": pay.get("transaction"), "network": pay.get("network"),
                    "amount_usdc": amount / 1e6 if amount else None},
    }


# ── payer wallet balance (free public RPC) ──────────────────────────────────

def parse_token_accounts_balance(payload: Any) -> float | None:
    """Sum uiAmount over getTokenAccountsByOwner (jsonParsed) results."""
    try:
        accounts = payload["result"]["value"]
    except (TypeError, KeyError):
        return None
    total = 0.0
    for acc in accounts or []:
        try:
            total += float(acc["account"]["data"]["parsed"]["info"]["tokenAmount"]["uiAmount"] or 0)
        except (TypeError, KeyError, ValueError):
            continue
    return total


def runway_days(balance_usdc: float) -> float:
    return balance_usdc / config.SOL_X402_EST_DAILY_BURN_USD


async def check_wallet_runway() -> float | None:
    """Log the payer wallet's USDC balance and days of runway. Never raises."""
    address = config.X402_SOLANA_WALLET_ADDRESS
    if not address:
        return None
    body = {"jsonrpc": "2.0", "id": 1, "method": "getTokenAccountsByOwner",
            "params": [address, {"mint": config.SOLANA_USDC_MINT}, {"encoding": "jsonParsed"}]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15),
                                         connector=aiohttp.TCPConnector(ssl=SSL_CTX)) as s:
            async with s.post(config.SOLANA_RPC_URL, json=body) as r:
                payload = await r.json(content_type=None)
        balance = parse_token_accounts_balance(payload)
        if balance is None:
            return None
        days = runway_days(balance)
        level = logging.WARNING if days < config.SOL_X402_RUNWAY_WARN_DAYS else logging.INFO
        log.log(level, "x402 wallet %s holds %.3f USDC (~%.0f days of runway)", address, balance, days)
        return balance
    except Exception as e:  # noqa: BLE001
        log.warning("wallet balance check failed (%s)", type(e).__name__)
        return None


# ── orchestrator ────────────────────────────────────────────────────────────

async def fetch_all(*, pay: bool = True) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(sol_list, sol_raw). `pay=False` skips the x402 call (no USDC spent)."""
    now = datetime.now(timezone.utc)
    a = coingecko.auth()
    log.info("CoinGecko plan: %s", a["plan"])

    async def _cg() -> tuple[Any, Any, Any, Any]:
        # Sequential on purpose: keeps the CoinGecko burst small on free plans.
        lst = await coingecko.fetch_sol_treasury_list(a)
        market = await coingecko.fetch_coin_market("solana", a)
        ents = await coingecko.fetch_treasury_entities(config.SOL_TREASURY_HOLDERS, a)
        txs = await fetch_transactions_cached(a, today_iso=now.date().isoformat())
        return lst, market, ents, txs

    async def _none() -> None:
        return None

    balance = await check_wallet_runway() if pay else None
    cg_res, quotes, onchain = await asyncio.gather(
        _cg(),
        fmp.fetch_quote_snapshots(list(config.SOL_TREASURY_FMP_SYMBOLS.values()), config.FMP_API_KEY),
        fetch_onchain_prices() if pay else _none(),
        return_exceptions=True,
    )
    for name, v in (("coingecko", cg_res), ("fmp", quotes), ("x402", onchain)):
        if isinstance(v, BaseException):
            log.warning("%s leg raised %s", name, type(v).__name__)
    lst, market, ents, txs = cg_res if isinstance(cg_res, tuple) else (None, None, None, None)
    if isinstance(onchain, dict) and onchain.get("payment"):
        await asyncio.sleep(3.0)   # let the settlement land before re-reading the balance
        balance = await check_wallet_runway() or balance
    if not ents:
        return lst, None
    return lst, {
        "fetched_at": now.isoformat(),
        "cg_plan": a["plan"],
        "sol_market": market,
        "entities": ents,
        "transactions": txs or {},
        "quotes": quotes if isinstance(quotes, dict) else {},
        "onchain": onchain if isinstance(onchain, dict) else None,
        "wallet_balance_usdc": balance if isinstance(balance, (int, float)) else None,
        "wallet_address": config.X402_SOLANA_WALLET_ADDRESS,
    }
