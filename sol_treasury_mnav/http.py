"""Small async GET helper with a 429/5xx retry. Never raises."""
from __future__ import annotations

import asyncio
import logging
import ssl
from typing import Any

import aiohttp
import certifi

log = logging.getLogger(__name__)
SSL_CTX = ssl.create_default_context(cafile=certifi.where())
_BACKOFFS = (5.0, 15.0)


def session(headers: dict[str, str] | None = None, timeout: int = 20) -> aiohttp.ClientSession:
    return aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=timeout),
        connector=aiohttp.TCPConnector(ssl=SSL_CTX),
        headers=headers or {},
    )


async def get_json(s: aiohttp.ClientSession, url: str, params: dict[str, str] | None = None,
                   *, label: str | None = None) -> Any:
    """JSON body or None. Retries twice on 429 and 5xx. Keys never reach the log."""
    label = label or url.split("?")[0]
    for attempt in range(len(_BACKOFFS) + 1):
        try:
            async with s.get(url, params=params or {}) as r:
                if r.status == 200:
                    return await r.json(content_type=None)
                retry = r.status == 429 or r.status >= 500
                log.warning("%s HTTP %s%s", label, r.status, " (retrying)" if retry and attempt < len(_BACKOFFS) else "")
                if not retry:
                    return None
        except Exception as e:  # noqa: BLE001
            log.warning("%s failed: %s", label, type(e).__name__)
        if attempt < len(_BACKOFFS):
            await asyncio.sleep(_BACKOFFS[attempt])
    return None
