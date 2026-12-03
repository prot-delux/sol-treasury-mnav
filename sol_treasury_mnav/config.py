"""Settings for the SOL Treasury mNAV tracker.

Secrets come from the environment (or a local .env file, see .env.example).
Everything else is a plain constant so the logic stays easy to read.
"""
from __future__ import annotations

import os
from pathlib import Path

try:  # optional: python-dotenv reads .env when present
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover
    pass

PACKAGE_DIR = Path(__file__).resolve().parent
CACHE_DIR = Path(os.environ.get("SOL_TREASURY_CACHE_DIR", ".cache"))


def _env(name: str) -> str | None:
    v = (os.environ.get(name) or "").strip()
    return v or None


# ── keys (all optional; without them use --demo) ───────────────────────────
COINGECKO_PRO_API_KEY = _env("COINGECKO_PRO_API_KEY")     # Analyst plan or above
COINGECKO_DEMO_API_KEY = _env("COINGECKO_DEMO_API_KEY")   # free Demo plan
FMP_API_KEY = _env("FMP_API_KEY")                         # market caps + Nasdaq price
X402_SOLANA_PRIVATE_KEY = _env("X402_SOLANA_PRIVATE_KEY")  # base58 keypair holding USDC on Solana
X402_SOLANA_WALLET_ADDRESS = _env("X402_SOLANA_WALLET_ADDRESS")

# ── tracked companies ──────────────────────────────────────────────────────
# Ten largest public-company SOL holders (CoinGecko /public_treasury/{id}).
SOL_TREASURY_HOLDERS: list[str] = [
    "forward-industries", "defi-dev", "upexi", "solana-company",
    "galaxy-digital-holdings-ltd", "yueda-digital-holding", "sol-strategies",
    "phoenix-group-plc", "bitgo-holdings", "defi-technologies",
]
SOL_TREASURY_NAME_OVERRIDES: dict[str, str] = {
    "defi-dev": "DeFi Development",
    "galaxy-digital-holdings-ltd": "Galaxy Digital",
    "phoenix-group-plc": "Phoenix Group",
}
SOL_TREASURY_TICKER_OVERRIDES: dict[str, str] = {
    "sol-strategies": "STKE",                # Nasdaq listing (CoinGecko lists HODL.CN)
    "phoenix-group-plc": "PHX (ADX)",
    "defi-technologies": "DEFI (Cboe CA)",
}
# Pure SOL treasury companies: FMP symbol for the market cap behind our own
# mNAV (market cap / (SOL held x SOL price)).
SOL_TREASURY_FMP_SYMBOLS: dict[str, str] = {
    "forward-industries": "FWDI",
    "defi-dev": "DFDV",
    "upexi": "UPXI",
    "solana-company": "HSDT",
    "sol-strategies": "STKE",
}
# SOL is a small part of a larger operating business: no mNAV, not in the verdict.
SOL_TREASURY_OPERATING: frozenset[str] = frozenset({
    "galaxy-digital-holdings-ltd", "yueda-digital-holding", "phoenix-group-plc",
    "bitgo-holdings", "defi-technologies",
})
# A cost estimated from purchase history is shown only when the priced buys
# cover at least this share of the SOL held.
SOL_COST_ESTIMATE_MIN_COVERAGE = 0.6
SOL_TREASURY_TX_CACHE = CACHE_DIR / "sol_treasury_tx.json"

# ── tokenized shares on Solana (mNAV After Hours) ──────────────────────────
SOL_TOKENIZED_SHARES: list[dict[str, str]] = [
    {"entity_id": "forward-industries", "token": "FWDI token", "issuer": "Backpack Securities",
     "mint": "FWDtiB5fXHdVAewPqvHPL2dh4aBC1C6GacQbePoQXKjz", "venue": "Raydium"},
    {"entity_id": "defi-dev", "token": "DFDVx", "issuer": "xStocks",
     "mint": "Xs2yquAgsHByNzx68WJC55WHjHBvG9JsMB7CWjTLyPy", "venue": "Meteora"},
]
SOL_ONCHAIN_X402_URL = "https://pro-api.coingecko.com/api/v3/x402/onchain/simple/networks/solana/token_price/"
SOL_X402_MAX_ATOMIC = 10_000            # refuse any offer above $0.01 (USDC has 6 decimals)
SOL_X402_EST_DAILY_BURN_USD = 0.01      # one $0.005 call per run, two runs a day
SOL_X402_RUNWAY_WARN_DAYS = 20.0
SOL_THIN_LIQUIDITY_USD = 50_000
SOLANA_RPC_URL = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
