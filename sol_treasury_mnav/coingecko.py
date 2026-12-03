"""CoinGecko API calls used by the tracker (all on the regular REST API).

  * /companies/public_treasury/solana          every listed company holding SOL
  * /public_treasury/{entity_id}               holdings + company-reported average cost
  * /public_treasury/{entity_id}/transaction_history   purchase history (cost estimate, charts)
  * /coins/markets?ids=solana                  SOL price, 24h change, circulating supply

The paid onchain price call over x402 lives in x402_solana.py.
"""
from __future__ import annotations

import logging
from typing import Any

from . import config
from .http import get_json, session

log = logging.getLogger(__name__)
CG_BASE = "https://api.coingecko.com/api/v3"
CG_PRO_BASE = "https://pro-api.coingecko.com/api/v3"


def auth() -> dict[str, Any]:
    """Host + header for the configured plan: Pro key first, then Demo, then keyless."""
    if config.COINGECKO_PRO_API_KEY:
        return {"base": CG_PRO_BASE, "headers": {"x-cg-pro-api-key": config.COINGECKO_PRO_API_KEY}, "plan": "pro"}
    if config.COINGECKO_DEMO_API_KEY:
        return {"base": CG_BASE, "headers": {"x-cg-demo-api-key": config.COINGECKO_DEMO_API_KEY}, "plan": "demo"}
    return {"base": CG_BASE, "headers": {}, "plan": "anonymous"}


def _trim_entity(d: dict[str, Any]) -> dict[str, Any]:
    holdings = []
    for h in d.get("holdings") or []:
        if isinstance(h, dict):
            holdings.append({
                "coin_id": h.get("coin_id"),
                "amount": h.get("amount"),
                "current_value_usd": h.get("current_value_usd"),
                # CoinGecko reports 0 / None when the company never disclosed it.
                "average_entry_value_usd": h.get("average_entry_value_usd") or None,
                "unrealized_pnl": h.get("unrealized_pnl"),
            })
    return {k: d.get(k) for k in ("id", "name", "symbol", "type", "m_nav",
                                  "total_treasury_value_usd", "unrealized_pnl")} | {"holdings": holdings}


def _trim_transaction(x: dict[str, Any]) -> dict[str, Any]:
    return {k: x.get(k) for k in ("date", "type", "holding_net_change", "holding_balance",
                                  "transaction_value_usd", "average_entry_value_usd", "source_url")}


async def fetch_sol_treasury_list(a: dict[str, Any]) -> dict[str, Any] | None:
    async with session(a["headers"]) as s:
        data = await get_json(s, f"{a['base']}/companies/public_treasury/solana", label="CoinGecko treasury list")
    return data if isinstance(data, dict) else None


async def fetch_treasury_entities(entity_ids: list[str], a: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    async with session(a["headers"]) as s:
        for eid in entity_ids:
            data = await get_json(s, f"{a['base']}/public_treasury/{eid}", label=f"CoinGecko entity {eid}")
            if isinstance(data, dict) and data.get("name"):
                out[eid] = _trim_entity(data)
    log.info("CoinGecko treasury entities fetched: %d/%d", len(out), len(entity_ids))
    return out


async def fetch_treasury_transactions(entity_ids: list[str], coin_id: str,
                                      a: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    async with session(a["headers"]) as s:
        for eid in entity_ids:
            data = await get_json(s, f"{a['base']}/public_treasury/{eid}/transaction_history",
                                  {"coin_ids": coin_id, "per_page": "250", "order": "date_asc"},
                                  label=f"CoinGecko transactions {eid}")
            txs = data.get("transactions") if isinstance(data, dict) else None
            if isinstance(txs, list):
                rows = [_trim_transaction(x) for x in txs if isinstance(x, dict)]
                out[eid] = sorted(rows, key=lambda r: r.get("date") or 0)
    log.info("CoinGecko treasury transactions fetched: %d/%d", len(out), len(entity_ids))
    return out


async def fetch_coin_market(coin_id: str, a: dict[str, Any]) -> dict[str, Any] | None:
    async with session(a["headers"]) as s:
        data = await get_json(s, f"{a['base']}/coins/markets", {"vs_currency": "usd", "ids": coin_id},
                              label="CoinGecko coins/markets")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    m = data[0]
    return {"price": m.get("current_price"), "change_24h_pct": m.get("price_change_percentage_24h"),
            "circulating_supply": m.get("circulating_supply")}
