"""x402 paid GET settled in USDC on Solana.

Flow: GET -> HTTP 402 with payment offers -> pick the Solana offer, refuse it
if it costs more than a cap -> sign an SPL USDC transfer with the payer
keypair -> GET again with the payment header -> 200 plus a
`payment-response` header carrying the settlement, including the Solana
transaction signature (which the page links on Solscan).

Only the Solana scheme is registered with the x402 client, so it can never
pick an offer on another chain.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger(__name__)

SOLANA_NETWORK_PREFIX = "solana"


def _offer_amount(req: Any) -> int | None:
    """Atomic amount of one payment requirement (v2 `amount`, v1 `max_amount_required`)."""
    raw = getattr(req, "amount", None) or getattr(req, "max_amount_required", None)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _is_solana(req: Any) -> bool:
    return str(getattr(req, "network", "")).lower().startswith(SOLANA_NETWORK_PREFIX)


def _new_session(timeout: int):
    """httpx client factory (patched in tests)."""
    import httpx
    return httpx.Client(timeout=timeout)


def _svm_http_client(private_key: str):
    """x402 HTTP helper with ONLY the Solana exact scheme registered, so the
    client can never pick an EVM offer. Patched in tests."""
    from x402 import x402ClientSync
    from x402.http import x402HTTPClientSync
    from x402.mechanisms.svm.exact.register import register_exact_svm_client
    from x402.mechanisms.svm.signers import KeypairSigner

    client = x402ClientSync()
    register_exact_svm_client(client, KeypairSigner.from_base58(private_key))
    return x402HTTPClientSync(client)


def decode_payment_response(headers: Any, http: Any = None) -> dict[str, Any] | None:
    """Settlement details from the paid response's `payment-response` header
    (v2) or `x-payment-response` (v1): {transaction, network, payer, amount}."""
    import base64
    import json

    if http is not None:
        try:
            s = http.get_payment_settle_response(headers.get)
            return {"transaction": getattr(s, "transaction", None),
                    "network": getattr(s, "network", None),
                    "payer": getattr(s, "payer", None),
                    "amount": getattr(s, "amount", None),
                    "success": getattr(s, "success", None)}
        except Exception:  # noqa: BLE001 - fall through to manual decode
            pass
    for name in ("payment-response", "x-payment-response"):
        raw = headers.get(name) if hasattr(headers, "get") else None
        if not raw:
            continue
        try:
            d = json.loads(base64.b64decode(raw))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(d, dict):
            return {"transaction": d.get("transaction"), "network": d.get("network"),
                    "payer": d.get("payer"), "amount": d.get("amount"),
                    "success": d.get("success")}
    return None


def _blocking_paid_get_svm(url: str, params: dict | None, private_key: str,
                           max_atomic: int, timeout: int) -> dict | None:
    """Synchronous x402 paid GET settled in USDC on Solana.

    Guards: pays only when the 402 challenge carries a Solana offer and that
    offer (and the payload actually built) costs at most `max_atomic` USDC
    units. Returns {"json": body, "payment": settlement-or-None, "amount_atomic": int}
    or None on any failure. Never raises.
    """
    try:
        http = _svm_http_client(private_key)
        with _new_session(timeout) as s:
            r = s.get(url, params=params or {})
            if r.status_code != 402:
                log.warning("x402 SVM: %s did not return 402 (got %s)", url, r.status_code)
                return None
            pr = http.get_payment_required_response(r.headers.get, r.content)
            offers = [a for a in (getattr(pr, "accepts", None) or []) if _is_solana(a)]
            if not offers:
                log.warning("x402 SVM: no Solana offer in the 402 challenge for %s", url)
                return None
            cheapest = min((_offer_amount(a) for a in offers if _offer_amount(a) is not None), default=None)
            if cheapest is None or cheapest > max_atomic:
                log.warning("x402 SVM: refusing %s, Solana offer %s atomic units > cap %s",
                            url, cheapest, max_atomic)
                return None
            payload = http.create_payment_payload(pr)
            accepted = getattr(payload, "accepted", None)
            amount = _offer_amount(accepted) if accepted is not None else cheapest
            if accepted is not None and (not _is_solana(accepted) or amount is None or amount > max_atomic):
                log.warning("x402 SVM: built payload is not a Solana offer within the cap, not sending")
                return None
            r2 = s.get(url, params=params or {}, headers=http.encode_payment_signature_header(payload))
            if r2.status_code != 200:
                log.warning("x402 SVM: paid call to %s failed: %s %s", url, r2.status_code, r2.text[:200])
                return None
            return {"json": r2.json(),
                    "payment": decode_payment_response(r2.headers, http),
                    "amount_atomic": amount}
    except Exception as e:  # network / signing / settlement
        log.warning("x402 SVM paid_get error for %s: %s", url, type(e).__name__)
        return None


async def paid_get_json_svm(
    url: str, *, private_key: str | None, params: dict | None = None,
    max_atomic: int = 10_000, timeout: int = 60,
) -> dict | None:
    """Async wrapper for the Solana paid GET (runs in a thread). Returns
    {"json", "payment", "amount_atomic"} or None. Skips without a key."""
    if not private_key:
        log.warning("x402 SVM: no Solana private key configured, skipping %s", url)
        return None
    return await asyncio.to_thread(_blocking_paid_get_svm, url, params, private_key, max_atomic, timeout)
