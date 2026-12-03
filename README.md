# SOL Treasury mNAV

**Which public companies hold SOL, what they paid for it, and what the stock market thinks it is worth. Priced around the clock: when Nasdaq closes, mNAV keeps updating from the companies' tokenized shares trading on Solana, bought per query over x402 with USDC on Solana.**

Live every day as Section "SOL Treasuries" on **[dailymarket.report](https://dailymarket.report/#sol-treasuries)**, a free macro and crypto dashboard. This repository is the feature on its own, runnable in one command.

**Demo video (2 min):** https://youtu.be/uV7UNhOCLac

![Overview](docs/screenshots/1-overview.png)

Built for the CoinGecko × Superteam **Long Tail** hackathon (Analytics, Data & Media track), December 2026.

## What it answers

SOL treasury companies raise money to buy SOL. Whether that works depends on two numbers most dashboards don't show together:

- **mNAV** (multiple of net asset value): market cap divided by the value of the SOL the company holds. Below 1× means the market values the company at less than its SOL, so new shares can't be issued to buy more SOL without destroying value per share.
- **Distance to cost**: how far SOL has to rise before the company's SOL is worth what it paid. CoinGecko reports a company's average cost when the company discloses it. When it doesn't, this tool estimates it from the company's purchase history, and only when the priced purchases cover at least 60% of the SOL held.

And one question nothing else answers: **what is mNAV right now, at 3 a.m. on a Sunday?** Nasdaq is closed, but Forward Industries (FWDI token by Backpack Securities) and DeFi Development (DFDVx by xStocks) trade as tokenized shares on Solana. Their onchain price gives a live mNAV while the stock market sleeps.

![mNAV After Hours](docs/screenshots/2-mnav-after-hours.png)

## Quick start

```bash
git clone https://github.com/prot-delux/sol-treasury-mnav.git
cd sol-treasury-mnav
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# No keys needed: renders the bundled snapshot of a real run (3 Dec 2026)
python -m sol_treasury_mnav --demo
open out/sol-treasuries.html
```

With keys (copy `.env.example` to `.env` and fill it in):

```bash
python -m sol_treasury_mnav                 # live data, pays 0.005 USDC for onchain prices
python -m sol_treasury_mnav --no-pay        # live data, skips the paid call
python -m sol_treasury_mnav --save-raw raw-today.json   # keep the snapshot
python -m sol_treasury_mnav --from-raw raw-today.json   # re-render it offline
python -m pytest -q                         # 22 tests, no network, never pays
```

The output is one self-contained HTML file (styles, logo and tooltips inline) that works on a phone as well as a desktop.

## How the CoinGecko API is used

| Endpoint | What it gives us |
|---|---|
| `GET /companies/public_treasury/solana` | Every listed company holding SOL: total SOL, value, share of supply. |
| `GET /public_treasury/{entity_id}` | Per-company holdings and the company-reported average cost (when disclosed). |
| `GET /public_treasury/{entity_id}/transaction_history` | Every tracked purchase and sale: the cost estimate, the "last activity" column and the holdings-over-time charts. Cached and refetched once per UTC day. |
| `GET /coins/markets?ids=solana` | SOL price, 24h change and circulating supply. |
| `GET /x402/onchain/simple/networks/solana/token_price/{mint1},{mint2}` (onchain API, **paid per call over x402**) | Price, 24h volume and liquidity of both tokenized shares on Solana in **one** call for $0.005. This feeds "mNAV now". |

The REST calls work on a Demo key, a Pro/Analyst key (sent as `x-cg-pro-api-key` to `pro-api.coingecko.com`) or no key at all. Code: [`coingecko.py`](sol_treasury_mnav/coingecko.py) and [`fetch.py`](sol_treasury_mnav/fetch.py).

## How Solana is used

1. **Payment rail (x402, USDC on Solana).** The onchain price endpoint answers HTTP 402 with payment offers. The client registers only the Solana scheme, refuses any offer above $0.01, signs an SPL USDC transfer with the payer keypair, retries the request with the payment header, and reads the settlement (including the Solana transaction signature) from the response. Every page links that transaction on Solscan. Code: [`x402_solana.py`](sol_treasury_mnav/x402_solana.py).
2. **Onchain market data.** The tokenized shares are Solana SPL tokens: FWDI token [`FWDtiB…XKjz`](https://solscan.io/token/FWDtiB5fXHdVAewPqvHPL2dh4aBC1C6GacQbePoQXKjz) (Backpack Securities, Raydium) and DFDVx [`Xs2yqu…LyPy`](https://solscan.io/token/Xs2yquAgsHByNzx68WJC55WHjHBvG9JsMB7CWjTLyPy) (xStocks, Meteora). Their DEX price, volume and liquidity come from CoinGecko's onchain (GeckoTerminal) data. Liquidity under $50k is flagged "thin", so a reader knows how much weight a price can bear.
3. **Wallet runway (Solana RPC).** Before and after the paid call, `getTokenAccountsByOwner` reads the payer's USDC balance and logs how many days of runway are left.

Real payments made by the live site, from the payer wallet [`FkRttGMf3G7onLEs4JtoaXEbVNo1kVUe2f6KfTWy9PGB`](https://solscan.io/account/FkRttGMf3G7onLEs4JtoaXEbVNo1kVUe2f6KfTWy9PGB):

- [First live payment, 2 Dec 2026 17:01 UTC](https://solscan.io/tx/4yNaBc1bMoKdt3NgnQrda263cGvVX1yBMENj3dH8aM3JYTEXXFURXpSjRxPiwxa5vXCCr6Q6o52VrGbA5i9o6inb).
- [3 Dec 2026 05:01 UTC](https://solscan.io/tx/vC5ytCY7rc7Qu5KaArBQM5fkPxVnMoTad8hKmsFP7i9TDzsUeEW1J9oUk5XZSw6rztaq4A7N9tVnrinMJuGv5iy) (the run bundled as the demo snapshot).
- [3 Dec 2026 08:30 UTC](https://solscan.io/tx/SRCKCcQucg8eDcujWpPey1GZ8t7Sfja1YdMdkRX29rbimVYbKX2Y81YUemCqYXggZZfg9L1rsTkPM8wKDo57dTX), paid by this repository's own code (`python -m sol_treasury_mnav`).

At two runs a day the feature costs about $0.01 a day in USDC.

## Methodology

- **mNAV** = market cap ÷ (SOL held × SOL price). Our own calculation everywhere; market caps come from Financial Modeling Prep. Companies where SOL is a small part of a bigger operating business (Galaxy, BitGo and others) show "operating business" and stay out of the verdict.
- **mNAV now** = mNAV at close × (onchain price ÷ Nasdaq close). Shares outstanding don't change overnight, so the market cap moves with the price.
- **Average cost**, first hit wins: company-reported via CoinGecko, then an estimate from priced purchases (shown with its coverage, e.g. "covers 85% of SOL"), then "not disclosed".
- **SOL to cost**: the rise SOL needs to get back to cost (red), or how far it can fall before holdings drop below cost (green).
- **Verdict**: "Below NAV" when the combined mNAV of the rated companies (their total market cap ÷ the total value of their SOL) is under 1×.
- **Nasdaq session** is computed in New York time, so daylight saving is handled; labels switch between "Nasdaq close" and "Nasdaq price" automatically.

![Largest holders](docs/screenshots/3-largest-holders.png)

## Made to teach

dailymarket.report is built as an educational site: every metric carries an ⓘ tooltip that says what it is and how it is computed, in plain words. The same tooltips ship here. Hover (or tap on a phone) on mNAV, mNAV at close, mNAV now, Avg Cost, Price vs Cost or SOL to Cost.

![Holdings over time](docs/screenshots/4-holdings-over-time.png)

## What was built during the hackathon

dailymarket.report has run since spring 2026. Everything in this repository was built from 1 December 2026 and went live on the site on 2 December:

- The SOL Treasuries section: own mNAV, cost estimate from purchase history, SOL to cost, verdict, holdings charts.
- mNAV After Hours: tokenized shares on Solana, priced over x402 with USDC on Solana.
- The Solana x402 client (the site's earlier x402 use was on Base only).

## Project layout

```
sol_treasury_mnav/
  __main__.py      CLI
  fetch.py         one run: CoinGecko, FMP, x402 onchain prices, wallet balance
  coingecko.py     CoinGecko REST calls
  x402_solana.py   x402 paid GET settled in USDC on Solana
  fmp.py           market caps and Nasdaq prices
  section.py       all calculations (mNAV, cost, after hours, charts)
  render.py        snapshot -> one HTML page
  templates/       page + tooltip text
  fixtures/        real snapshot from 3 Dec 2026 for --demo
tests/             22 tests; x402 is mocked and never pays
```

## Data attribution

Data provided by [CoinGecko](https://www.coingecko.com/en/api). Market caps and Nasdaq prices by [Financial Modeling Prep](https://site.financialmodelingprep.com/). Not investment advice.

## License

MIT.
