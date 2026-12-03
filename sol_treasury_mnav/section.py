"""Section transformer: SOL Treasuries (added 2026-12-02).

Inputs: CoinGecko's public-company SOL list (cg_treasuries_raw["solana"]) and
the `sol_treasury_raw` slot built by app/providers/sol_treasury.py.

Blocks:
  * Headline tiles: SOL held, share of circulating supply, value (+24h),
    number of companies, how many rated companies trade below NAV.
  * mNAV After Hours: tokenized shares of Forward Industries (Backpack) and
    DeFi Development (xStocks) on Solana. mNAV at the Nasdaq price vs mNAV at
    the onchain price, which keeps moving while Nasdaq is closed.
  * Largest holders: holdings, value, average cost, price vs cost, our own
    mNAV, how far SOL is from each company's cost, last activity.
  * Holdings over time: four small step charts, rendered here as inline SVG
    (the site has no JS chart library).

mNAV is OUR calculation everywhere: market cap (FMP) ÷ (SOL held × SOL
price). CoinGecko's own m_nav is not used. Operating businesses whose SOL is
a small part of the company (config.SOL_TREASURY_OPERATING) get no mNAV and
stay out of the verdict.

Average cost, first hit wins:
  1. Company-reported figure via CoinGecko (average_entry_value_usd).
  2. Estimate from priced buys in CoinGecko's purchase history, when those
     buys cover >= config.SOL_COST_ESTIMATE_MIN_COVERAGE of the SOL held.
  3. "not disclosed".
"""
from __future__ import annotations

import html
import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import config

_NY = ZoneInfo("America/New_York")


# ── formatting ───────────────────────────────────────────────────────────

def _usd(v: float | None) -> str:
    if not isinstance(v, (int, float)):
        return "n/a"
    a, sign = abs(v), ("−" if v < 0 else "")
    if a >= 1e9:
        return f"{sign}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:.1f}M"
    return f"{sign}${a:,.0f}"


def _usd_k(v: float | None) -> str:
    if not isinstance(v, (int, float)):
        return "n/a"
    return f"${v / 1e6:.2f}M" if v >= 1e6 else f"${v / 1e3:.1f}k"


def _sol(v: float | None) -> str:
    if not isinstance(v, (int, float)):
        return "n/a"
    return f"{v / 1e6:.2f}M" if v >= 1e6 else f"{v / 1e3:.1f}k"


def _signed(v: float, fmt: str = ".1f") -> str:
    return ("+" if v > 0 else ("−" if v < 0 else "")) + format(abs(v), fmt)


def _gap_class(v: float) -> str:
    return "neg" if v < -0.0005 else ("pos" if v > 0.0005 else "muted")


def _day(ms: Any) -> date | None:
    try:
        return datetime.fromtimestamp(float(ms) / 1000, timezone.utc).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _fdate(d: date) -> str:
    return d.strftime("%-d %b %Y")


def _ticker(eid: str, symbol: str | None) -> str:
    return config.SOL_TREASURY_TICKER_OVERRIDES.get(eid) or (symbol or "").split(".")[0]


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# ── maths (unit-tested) ─────────────────────────────────────────────────

def compute_mnav(market_cap: float | None, sol_held: float | None, sol_price: float | None) -> float | None:
    """Multiple of net asset value: market cap ÷ (SOL held × SOL price)."""
    if not all(isinstance(x, (int, float)) and x > 0 for x in (market_cap, sol_held, sol_price)):
        return None
    return market_cap / (sol_held * sol_price)


def estimate_cost(transactions: list[dict[str, Any]] | None, held: float | None) -> dict[str, float] | None:
    """Average cost from priced buys: sum(USD) ÷ sum(SOL bought), plus the
    share of today's holdings those buys cover. None without priced buys."""
    units = usd = 0.0
    for x in transactions or []:
        chg, val = _num(x.get("holding_net_change")), _num(x.get("transaction_value_usd"))
        if x.get("type") != "buy" or not chg or chg <= 0 or not val or val <= 0:
            continue
        units += chg
        usd += val
    if units <= 0 or not isinstance(held, (int, float)) or held <= 0:
        return None
    return {"avg": usd / units, "units": units, "coverage": units / held}


def resolve_cost(holding: dict[str, Any], transactions: list[dict[str, Any]] | None,
                 held: float) -> dict[str, Any]:
    """{avg, units, source, coverage, word}: exactly one of avg / word is set."""
    rep = _num(holding.get("average_entry_value_usd"))
    if rep and rep > 0:
        return {"avg": rep, "units": held, "source": "company · via CoinGecko",
                "coverage": None, "word": None, "estimate": False}
    est = estimate_cost(transactions, held)
    if est and est["coverage"] >= config.SOL_COST_ESTIMATE_MIN_COVERAGE:
        return {"avg": est["avg"], "units": min(est["units"], held),
                "source": "estimate from purchase history · via CoinGecko",
                "coverage": min(est["coverage"], 1.0), "word": None, "estimate": True}
    return {"avg": None, "units": None, "source": None, "coverage": None,
            "word": "not disclosed", "estimate": False}


def to_cost(avg: float, price: float) -> dict[str, str]:
    """SOL to Cost cell. Below cost: red '+X%' rise needed. At or above cost:
    green 'X%' cushion SOL can fall before holdings drop below cost."""
    need = avg / price - 1
    if need > 0:
        return {"str": f"+{need:.0%}", "class": "neg", "note": "rise needed, already below cost"}
    return {"str": f"{-need:.0%}", "class": "pos",
            "note": "SOL can fall this far before holdings drop below cost"}


def nasdaq_session(at: datetime) -> dict[str, Any]:
    """Whether Nasdaq's regular session was open at `at` (weekday 9:30-16:00
    New York; exchange holidays are not modelled), the UTC close time of the
    most recent completed session, and today's close hour in UTC."""
    ny = at.astimezone(_NY)
    is_open = ny.weekday() < 5 and time(9, 30) <= ny.time() < time(16, 0)
    d = ny.date()
    if ny.weekday() >= 5 or ny.time() < time(16, 0):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    last_close = datetime.combine(d, time(16, 0), _NY).astimezone(timezone.utc)
    close_today = datetime.combine(ny.date(), time(16, 0), _NY).astimezone(timezone.utc)
    return {"open": is_open, "last_close_utc": last_close,
            "close_hour_utc": close_today.strftime("%H:%M")}


# ── charts (inline SVG, no JS) ──────────────────────────────────────────

def _nice_max(v: float) -> float:
    if v <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(v))
    half = mag / 2
    return math.ceil(v / half) * half


def _axis_label(v: float) -> str:
    if v == 0:
        return "0"
    return f"{v / 1e6:g}M" if v >= 1e6 else f"{v / 1e3:g}k"


def build_chart(name: str, txs: list[dict[str, Any]], x0: date, x1: date, ymax: float) -> dict[str, Any] | None:
    pts = [(d, _num(t.get("holding_balance")), t) for t in txs
           if (d := _day(t.get("date"))) and _num(t.get("holding_balance")) is not None]
    pts.sort(key=lambda p: p[0])
    span = (x1 - x0).days
    if not pts or span <= 0:
        return None

    def X(d: date) -> float:
        return max(0.0, min(1000.0, (d - x0).days / span * 1000))

    def Y(v: float) -> float:
        return (1 - v / ymax) * 100

    path = f"M{X(pts[0][0]):.1f} 100 V{Y(pts[0][1]):.2f}"
    for d, bal, _ in pts[1:]:
        path += f" H{X(d):.1f} V{Y(bal):.2f}"
    path += " H1000"
    dots = []
    for d, bal, t in pts:
        chg = _num(t.get("holding_net_change")) or 0
        sold = t.get("type") == "sell"
        tip = [_fdate(d), f"{'Sold' if sold else 'Bought'} {_sol(abs(chg))} SOL",
               f"Holdings after {_sol(bal)} SOL"]
        px, usd = _num(t.get("average_entry_value_usd")), _num(t.get("transaction_value_usd"))
        if px:
            tip.append(f"Price paid ${px:,.2f}")
        if usd:
            tip.append(f"Amount {_usd(usd)}")
        dots.append({"cx": f"{X(d) / 10:.2f}", "cy": f"{Y(bal):.2f}", "sell": sold,
                     "title": html.escape(" · ".join(tip))})
    return {"name": name, "latest_str": f"{_sol(pts[-1][1])} SOL", "path": path,
            "area": path + " V100 Z", "dots": dots,
            "aria": html.escape(f"{name} SOL holdings over time")}


def _x_ticks(x0: date, x1: date) -> list[dict[str, str]]:
    span = (x1 - x0).days
    out = []
    for y in range(x0.year, x1.year + 1):
        for m in (1, 7):
            d = date(y, m, 1)
            frac = (d - x0).days / span if span else -1
            if 0.06 < frac < 0.94:
                out.append({"left": f"{frac * 100:.2f}", "label": d.strftime("%b %Y")})
    return out[::2] if len(out) > 4 else out


# ── after-hours block ────────────────────────────────────────────────────

def _after_hours(rows_by_id: dict[str, dict[str, Any]], quotes: dict[str, Any], onchain: dict[str, Any] | None,
                 sol_price: float, fetched_at: datetime) -> dict[str, Any] | None:
    session = nasdaq_session(fetched_at)
    prices = (onchain or {}).get("prices") or {}
    oc_at = None
    try:
        oc_at = datetime.fromisoformat((onchain or {}).get("fetched_at"))
    except (TypeError, ValueError):
        pass
    cards = []
    for t in config.SOL_TOKENIZED_SHARES:
        r = rows_by_id.get(t["entity_id"])
        q = quotes.get(config.SOL_TREASURY_FMP_SYMBOLS.get(t["entity_id"], "")) or {}
        nq, mcap = _num(q.get("price")), _num(q.get("market_cap"))
        if not r or not nq or not mcap or not r["value_usd"]:
            continue
        mnav_close = mcap / r["value_usd"]
        card = {
            "name": r["name"], "ticker": r["ticker"], "token": t["token"], "issuer": t["issuer"],
            "venue": t["venue"], "mint": t["mint"], "mint_short": f"{t['mint'][:6]}…{t['mint'][-4:]}",
            "nasdaq_str": f"${nq:.2f}",
            "mnav_close": mnav_close, "mnav_close_str": f"{mnav_close:.2f}×",
            "onchain": None, "mnav_now": None, "gap_pct": None,
        }
        p = prices.get(t["mint"])
        if p and _num(p.get("price")):
            px = float(p["price"])
            shares = mcap / nq
            mnav_now = shares * px / r["value_usd"]
            gap = px / nq - 1
            mch = mnav_now / mnav_close - 1
            liq, vol = _num(p.get("liquidity_usd")), _num(p.get("volume_24h"))
            card.update({
                "onchain": px, "onchain_str": f"${px:.2f}",
                "gap_pct": gap * 100, "gap_str": f"{_signed(gap * 100)}%", "gap_class": _gap_class(gap),
                "mnav_now": mnav_now, "mnav_now_str": f"{mnav_now:.2f}×",
                "mnav_change_str": f"{_signed(mch * 100)}%", "mnav_change_class": _gap_class(mch),
                "volume_str": _usd_k(vol), "liquidity_str": _usd_k(liq),
                "thin": isinstance(liq, (int, float)) and liq < config.SOL_THIN_LIQUIDITY_USD,
            })
        cards.append(card)
    if not cards:
        return None

    pay = (onchain or {}).get("payment") or {}
    sig = pay.get("transaction")
    amount = pay.get("amount_usdc")
    wallet = config.X402_SOLANA_WALLET_ADDRESS
    if session["open"]:
        nasdaq_label, nasdaq_sub = "Nasdaq price", f"live · {fetched_at.astimezone(timezone.utc):%H:%M} UTC"
        mnav_nq_label = "mNAV on Nasdaq"
        state_note = (f"Nasdaq was open at fetch time ({fetched_at.astimezone(timezone.utc):%H:%M} UTC), "
                      "so the onchain price is tracking a live market.")
    else:
        nasdaq_label, nasdaq_sub = "Nasdaq close", f"{session['last_close_utc']:%-d %b %H:%M} UTC"
        mnav_nq_label = "mNAV at close"
        state_note = (f"Nasdaq was closed at fetch time ({fetched_at.astimezone(timezone.utc):%-d %b %H:%M} UTC), "
                      "so mNAV now reflects trading on Solana only.")
    return {
        "cards": cards,
        "has_onchain": any(c["onchain"] is not None for c in cards),
        "onchain_at_str": f"{oc_at.astimezone(timezone.utc):%-d %b %H:%M} UTC" if oc_at else None,
        "nasdaq_open": session["open"],
        "nasdaq_label": nasdaq_label, "nasdaq_sub": nasdaq_sub, "mnav_nasdaq_label": mnav_nq_label,
        "close_hour_utc": session["close_hour_utc"],
        "state_note": state_note,
        "wallet": wallet,
        "wallet_url": f"https://solscan.io/account/{wallet}" if wallet else None,
        "payment_tx": sig,
        "payment_tx_short": f"{sig[:6]}…{sig[-4:]}" if sig else None,
        "payment_tx_url": f"https://solscan.io/tx/{sig}" if sig else None,
        "payment_amount_str": f"{amount:g}" if isinstance(amount, (int, float)) and amount > 0 else None,
    }


# ── public entry point ──────────────────────────────────────────────────

def build_sol_treasuries_context(
    sol_list: dict[str, Any] | None,
    sol_raw: dict[str, Any] | None,
    *,
    section_intro_text: str | None = None,
) -> dict[str, Any] | None:
    raw = sol_raw or {}
    ents = raw.get("entities") or {}
    lst = sol_list or {}
    if not ents:
        return None
    market = raw.get("sol_market") or {}
    total = _num(lst.get("total_holdings"))
    price = _num(market.get("price"))
    if not price and total and _num(lst.get("total_value_usd")):
        price = lst["total_value_usd"] / total
    if not price:
        return None
    try:
        fetched_at = datetime.fromisoformat(raw.get("fetched_at"))
    except (TypeError, ValueError):
        fetched_at = datetime.now(timezone.utc)
    quotes = raw.get("quotes") or {}
    txs_all = raw.get("transactions") or {}

    rows: list[dict[str, Any]] = []
    for eid in config.SOL_TREASURY_HOLDERS:
        ent = ents.get(eid)
        h = next((x for x in (ent or {}).get("holdings") or [] if x.get("coin_id") == "solana"), None)
        held = _num((h or {}).get("amount"))
        if not held:
            continue
        value = held * price
        txs = txs_all.get(eid) or []
        cost = resolve_cost(h, txs, held)
        row: dict[str, Any] = {
            "entity_id": eid,
            "name": config.SOL_TREASURY_NAME_OVERRIDES.get(eid) or ent.get("name") or eid,
            "ticker": _ticker(eid, ent.get("symbol")),
            "held": held, "held_str": _sol(held),
            "value_usd": value, "value_str": _usd(value),
            "avg_cost": cost["avg"], "cost_word": cost["word"], "cost_source": cost["source"],
            "cost_estimate": cost["estimate"],
            "coverage_str": f"covers {cost['coverage']:.0%} of SOL" if cost["coverage"] else None,
            "avg_cost_str": None, "cost_total_str": None, "vs_cost_str": None, "vs_cost_class": None,
            "pnl_str": None, "to_cost": None,
        }
        if cost["avg"]:
            units = cost["units"]
            pv = price / cost["avg"] - 1
            row.update({
                "avg_cost_str": f"${cost['avg']:,.0f}",
                "cost_total_str": _usd(cost["avg"] * units),
                "vs_cost_pct": pv * 100,
                "vs_cost_str": f"{_signed(pv * 100)}%",
                "vs_cost_class": "neg" if pv < 0 else "pos",
                "pnl_str": _usd((price - cost["avg"]) * units),
                "to_cost": to_cost(cost["avg"], price),
            })
        operating = eid in config.SOL_TREASURY_OPERATING
        sym = config.SOL_TREASURY_FMP_SYMBOLS.get(eid)
        mcap = _num((quotes.get(sym) or {}).get("market_cap")) if sym else None
        mnav = None if operating else compute_mnav(mcap, held, price)
        row.update({
            "operating": operating, "market_cap": mcap, "mnav": mnav,
            "mnav_str": f"{mnav:.2f}×" if mnav is not None else None,
            "mnav_class": ("neg" if mnav < 1 else "pos") if mnav is not None else None,
            "mnav_word": "operating business" if operating else ("not tracked" if mnav is None else None),
            "nav_pill": ("Below NAV" if mnav < 1 else "Above NAV") if mnav is not None else None,
        })
        last = txs[-1] if txs else None
        ld = _day(last.get("date")) if last else None
        row["last_str"] = _fdate(ld) if ld else None
        row["last_kind"] = ("sold" if last.get("type") == "sell" else "bought") if ld else None
        rows.append(row)
    if not rows:
        return None
    rows.sort(key=lambda r: -r["held"])

    rated = [r for r in rows if r["mnav"] is not None]
    below = [r for r in rated if r["mnav"] < 1]
    w_mnav = (sum(r["market_cap"] for r in rated) / sum(r["value_usd"] for r in rated)) if rated else None
    if w_mnav is None:
        label, klass = "No mNAV data", "neutral"
    elif w_mnav < 1:
        label, klass = "Below NAV", "bearish"
    else:
        label, klass = "Above NAV", "bullish"

    total = total or sum(r["held"] for r in rows)
    circ = _num(market.get("circulating_supply"))
    ch24 = _num(market.get("change_24h_pct"))
    n_co = len(lst.get("companies") or []) or len(rows)
    tiles = {
        "held_str": _sol(total),
        "share_str": f"{total / circ:.2%}" if circ else "n/a",
        "circ_str": f"{circ / 1e6:.0f}M" if circ else None,
        "value_str": _usd(total * price),
        "change_str": f"{ch24:+.2f}%".replace("-", "−") if ch24 is not None else None,
        "change_class": ("neg" if ch24 < 0 else "pos") if ch24 is not None else None,
        "price_str": f"${price:,.2f}",
        "companies": n_co,
        "below_str": f"{len(below)} of {len(rated)}",
    }

    # Charts: four largest holders with a purchase history, shared axes.
    chart_rows = [r for r in rows if txs_all.get(r["entity_id"])][:4]
    charts: list[dict[str, Any]] = []
    x_ticks: list[dict[str, str]] = []
    y_ticks: list[dict[str, str]] = []
    if chart_rows:
        first = min((_day(t.get("date")) for r in chart_rows for t in txs_all[r["entity_id"]]
                     if _day(t.get("date"))), default=None)
        top = max((_num(t.get("holding_balance")) or 0) for r in chart_rows for t in txs_all[r["entity_id"]])
        x1 = fetched_at.date()
        if first and first < x1 and top > 0:
            x0 = date(first.year, first.month, 1)
            ymax = _nice_max(top)
            for r in chart_rows:
                c = build_chart(r["name"], txs_all[r["entity_id"]], x0, x1, ymax)
                if c:
                    charts.append(c)
            x_ticks = _x_ticks(x0, x1)
            y_ticks = [{"top": f"{(1 - v / ymax) * 100:.2f}", "label": _axis_label(v)}
                       for v in (ymax, ymax / 2, 0)]

    rows_by_id = {r["entity_id"]: r for r in rows}
    after_hours = _after_hours(rows_by_id, quotes, raw.get("onchain"), price, fetched_at)

    with_cost = [r for r in rows if r["avg_cost"]]
    intro = section_intro_text or (
        f"Public companies hold {tiles['held_str']} SOL worth {tiles['value_str']}. "
        "mNAV compares each company's market value with the SOL it holds."
    )
    return {
        "section_judgement_label": label,
        "section_judgement_class": klass,
        "weighted_mnav": w_mnav,
        "weighted_mnav_str": f"{w_mnav:.2f}×" if w_mnav is not None else "n/a",
        "intro_paragraph": intro,
        "tiles": tiles,
        "rows": rows,
        "rated_count": len(rated),
        "below_nav_count": len(below),
        "below_cost_count": sum(1 for r in with_cost if r["avg_cost"] > price),
        "with_cost_count": len(with_cost),
        "total_sol": total,
        "total_value_usd": total * price,
        "sol_price": price,
        "after_hours": after_hours,
        "charts": charts,
        "chart_x_ticks": x_ticks,
        "chart_y_ticks": y_ticks,
        "cg_plan": raw.get("cg_plan"),
    }
