"""Financial Modeling Prep quotes: market cap (for mNAV) and the Nasdaq price."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from .http import get_json, session

log = logging.getLogger(__name__)
FMP_STABLE = "https://financialmodelingprep.com/stable"


def _f(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def parse_quote(data: object) -> dict[str, Any]:
    row = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
    ts = row.get("timestamp")
    return {"price": _f(row.get("price")), "market_cap": _f(row.get("marketCap")),
            "previous_close": _f(row.get("previousClose")), "pct_24h": _f(row.get("changePercentage")),
            "timestamp": int(ts) if isinstance(ts, (int, float)) else None}


async def fetch_quote_snapshots(symbols: list[str], api_key: str | None) -> dict[str, dict[str, Any]]:
    """{symbol: {price, market_cap, previous_close, pct_24h, timestamp}}; failed symbols left out."""
    if not api_key:
        log.warning("FMP_API_KEY not set: no market caps, so no mNAV")
        return {}
    out: dict[str, dict[str, Any]] = {}
    async with session(timeout=30) as s:
        async def _one(sym: str) -> tuple[str, dict[str, Any]]:
            return sym, parse_quote(await get_json(s, f"{FMP_STABLE}/quote", {"symbol": sym, "apikey": api_key},
                                                   label=f"FMP quote {sym}"))
        for sym, q in await asyncio.gather(*[_one(x) for x in symbols]):
            if q.get("price") is not None:
                out[sym] = q
    return out
