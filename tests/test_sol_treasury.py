"""SOL Treasury mNAV: maths, cost estimate, section build from fixtures,
x402 on Solana (mocked only, never pays), provider helpers."""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sol_treasury_mnav import coingecko, config
from sol_treasury_mnav import fetch as sol_treasury
from sol_treasury_mnav import section as st
from sol_treasury_mnav import x402_solana as x402_fetch

FIX = Path(__file__).parent / "fixtures"


def _fixtures():
    return (json.loads((FIX / "sol_treasury_list.json").read_text()),
            json.loads((FIX / "sol_treasury_raw.json").read_text()))


# ── maths ─────────────────────────────────────────────────────────────────

def test_mnav_is_market_cap_over_sol_value():
    assert st.compute_mnav(450e6, 10e6, 100.0) == pytest.approx(0.45)
    assert st.compute_mnav(2e9, 10e6, 100.0) == pytest.approx(2.0)
    for bad in [(None, 1, 1), (1, 0, 1), (1, 1, None), (-5, 1, 1)]:
        assert st.compute_mnav(*bad) is None


def test_cost_estimate_uses_priced_buys_only_and_reports_coverage():
    txs = [
        {"type": "buy", "holding_net_change": 100, "transaction_value_usd": 20_000},   # $200
        {"type": "buy", "holding_net_change": 300, "transaction_value_usd": 30_000},   # $100
        {"type": "buy", "holding_net_change": 50, "transaction_value_usd": 0.0},       # unpriced
        {"type": "sell", "holding_net_change": -40, "transaction_value_usd": 9_000},   # sale
    ]
    est = st.estimate_cost(txs, held=500)
    assert est["avg"] == pytest.approx(125.0)          # 50,000 / 400
    assert est["coverage"] == pytest.approx(0.8)       # 400 / 500
    assert st.estimate_cost([], 500) is None
    assert st.estimate_cost(txs, 0) is None


def test_resolve_cost_order_and_min_coverage():
    txs = [{"type": "buy", "holding_net_change": 400, "transaction_value_usd": 50_000}]
    reported = st.resolve_cost({"average_entry_value_usd": 150.0}, txs, 500)
    assert reported["avg"] == 150.0 and reported["source"] == "company · via CoinGecko"
    assert reported["estimate"] is False

    est = st.resolve_cost({"average_entry_value_usd": None}, txs, 500)
    assert est["estimate"] and est["avg"] == pytest.approx(125.0)
    assert est["coverage"] == pytest.approx(0.8)
    assert "estimate from purchase history" in est["source"]

    # Below the minimum coverage the estimate is not shown.
    low = st.resolve_cost({}, txs, 400 / (config.SOL_COST_ESTIMATE_MIN_COVERAGE - 0.01))
    assert low["avg"] is None and low["word"] == "not disclosed"


def test_sol_to_cost_colour_logic():
    below = st.to_cost(avg=220.0, price=72.31)
    assert below["class"] == "neg" and below["str"] == "+204%"
    assert "rise needed" in below["note"]
    above = st.to_cost(avg=50.0, price=100.0)
    assert above["class"] == "pos" and above["str"] == "50%"
    assert "fall" in above["note"]


def test_nasdaq_session_open_closed_and_last_close():
    # Wed 2 Dec 2026 10:05 UTC = 05:05 New York (EST): closed, last close Tue 21:00 UTC.
    s = st.nasdaq_session(datetime(2026, 12, 2, 10, 5, tzinfo=timezone.utc))
    assert not s["open"] and s["last_close_utc"] == datetime(2026, 12, 1, 21, 0, tzinfo=timezone.utc)
    assert s["close_hour_utc"] == "21:00"
    # 17:00 UTC on a weekday in winter = 12:00 New York: open.
    assert st.nasdaq_session(datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc))["open"]
    # Saturday: closed, last close Friday.
    sat = st.nasdaq_session(datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc))
    assert not sat["open"] and sat["last_close_utc"].date() == date(2026, 12, 4)
    # Summer (EDT): the close is 20:00 UTC.
    assert st.nasdaq_session(datetime(2026, 7, 1, 5, 0, tzinfo=timezone.utc))["close_hour_utc"] == "20:00"


# ── section build with fixture data ───────────────────────────────────────

def test_section_build_from_fixtures():
    lst, raw = _fixtures()
    ctx = st.build_sol_treasuries_context(lst, raw)
    rows = {r["entity_id"]: r for r in ctx["rows"]}

    assert ctx["tiles"]["held_str"] == "18.82M"
    assert ctx["tiles"]["share_str"] == "3.18%"
    assert ctx["tiles"]["companies"] == 24
    assert ctx["tiles"]["price_str"] == "$72.31"
    # Our own mNAV: FMP market cap / (SOL held × SOL price), never CoinGecko's m_nav.
    fwd = rows["forward-industries"]
    assert fwd["mnav"] == pytest.approx(287_606_514 / (8_727_694 * 72.31))
    assert fwd["mnav_str"] == "0.46×" and fwd["nav_pill"] == "Below NAV"
    # Purchase-history estimates for the two names without a reported cost.
    assert fwd["avg_cost_str"] == "$220" and fwd["coverage_str"] == "covers 85% of SOL"
    assert rows["defi-dev"]["avg_cost_str"] == "$157" and rows["defi-dev"]["coverage_str"] == "covers 82% of SOL"
    assert rows["upexi"]["cost_source"] == "company · via CoinGecko"
    # Operating businesses: no mNAV, out of the verdict.
    assert rows["galaxy-digital-holdings-ltd"]["mnav"] is None
    assert rows["galaxy-digital-holdings-ltd"]["mnav_word"] == "operating business"
    assert ctx["rated_count"] == 5 and ctx["below_nav_count"] == 5
    assert ctx["tiles"]["below_str"] == "5 of 5"
    assert ctx["section_judgement_label"] == "Below NAV"
    w = sum(q["market_cap"] for q in raw["quotes"].values()) / sum(
        rows[e]["value_usd"] for e in config.SOL_TREASURY_FMP_SYMBOLS)
    assert ctx["weighted_mnav"] == pytest.approx(w)
    # Display tickers and sort order.
    assert rows["sol-strategies"]["ticker"] == "STKE"
    assert [r["entity_id"] for r in ctx["rows"]][:2] == ["forward-industries", "defi-dev"]
    # Never a bare value-less cell.
    for r in ctx["rows"]:
        assert r["avg_cost_str"] or r["cost_word"]
        assert r["mnav_str"] or r["mnav_word"]


def test_after_hours_block_maths_and_payment():
    lst, raw = _fixtures()
    ah = st.build_sol_treasuries_context(lst, raw)["after_hours"]
    assert [c["ticker"] for c in ah["cards"]] == ["FWDI", "DFDV"]
    fwd = ah["cards"][0]
    sol_value = 8_727_694 * 72.31
    shares = 287_606_514 / 3.77
    assert fwd["mnav_close"] == pytest.approx(287_606_514 / sol_value)
    assert fwd["mnav_now"] == pytest.approx(shares * 3.7306100563 / sol_value)
    assert fwd["gap_str"] == "−1.0%" and fwd["gap_class"] == "neg"
    assert fwd["thin"] is True                           # $47.3k < $50k
    assert ah["cards"][1]["thin"] is False
    assert not ah["nasdaq_open"] and ah["nasdaq_label"] == "Nasdaq close"
    assert ah["nasdaq_sub"] == "1 Dec 21:00 UTC"
    assert ah["payment_tx_url"].startswith("https://solscan.io/tx/")
    assert ah["payment_amount_str"] == "0.005"


def test_after_hours_without_onchain_or_payment_is_honest():
    lst, raw = _fixtures()
    raw["onchain"] = None
    ah = st.build_sol_treasuries_context(lst, raw)["after_hours"]
    assert not ah["has_onchain"] and ah["payment_tx_url"] is None
    assert all(c["mnav_now"] is None and c["mnav_close"] for c in ah["cards"])


def test_after_hours_labels_when_nasdaq_open():
    lst, raw = _fixtures()
    raw["fetched_at"] = "2026-12-02T17:02:00+00:00"
    ah = st.build_sol_treasuries_context(lst, raw)["after_hours"]
    assert ah["nasdaq_open"] and ah["nasdaq_label"] == "Nasdaq price"
    assert "open" in ah["state_note"]


def test_charts_are_inline_svg_data():
    lst, raw = _fixtures()
    ctx = st.build_sol_treasuries_context(lst, raw)
    assert len(ctx["charts"]) == 4
    c = ctx["charts"][0]
    assert c["path"].startswith("M") and c["area"].endswith("Z")
    assert all(0 <= float(d["cx"]) <= 100 and 0 <= float(d["cy"]) <= 100 for d in c["dots"])
    assert [t["label"] for t in ctx["chart_y_ticks"]] == ["9M", "4.5M", "0"]


def test_section_none_without_entities():
    assert st.build_sol_treasuries_context(None, None) is None
    assert st.build_sol_treasuries_context({}, {"entities": {}}) is None


# ── x402 on Solana (mocked, never pays) ───────────────────────────────────

class _Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.content = b""
        self.text = json.dumps(body or {})

    def json(self):
        return self._body


class _Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, params=None, headers=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        return self.responses.pop(0)


class _Http:
    def __init__(self, accepts, accepted=None):
        self.pr = SimpleNamespace(accepts=accepts)
        self.accepted = accepted or (accepts[0] if accepts else None)
        self.created = 0

    def get_payment_required_response(self, get, content):
        return self.pr

    def create_payment_payload(self, pr):
        self.created += 1
        return SimpleNamespace(accepted=self.accepted)

    def encode_payment_signature_header(self, payload):
        return {"PAYMENT-SIGNATURE": "signed"}

    def get_payment_settle_response(self, get):
        raise ValueError("use manual decode")


SOL_OFFER = SimpleNamespace(network="solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", amount="5000", asset="USDC")
BASE_OFFER = SimpleNamespace(network="eip155:8453", amount="5000", asset="USDC")


def _patch(monkeypatch, session, http):
    monkeypatch.setattr(x402_fetch, "_new_session", lambda timeout: session)
    monkeypatch.setattr(x402_fetch, "_svm_http_client", lambda key: http)


def test_svm_paid_get_success_returns_json_and_tx(monkeypatch):
    settle = base64.b64encode(json.dumps(
        {"success": True, "transaction": "5igTx", "network": SOL_OFFER.network, "amount": "5000"}).encode()).decode()
    body = json.loads((FIX / "cg_onchain_token_price.json").read_text())
    sess = _Session([_Resp(402), _Resp(200, body, {"payment-response": settle})])
    http = _Http([BASE_OFFER, SOL_OFFER], accepted=SOL_OFFER)
    _patch(monkeypatch, sess, http)
    out = x402_fetch._blocking_paid_get_svm("https://x/u", {"a": "1"}, "k", 10_000, 5)
    assert out["json"] == body and out["payment"]["transaction"] == "5igTx"
    assert out["amount_atomic"] == 5000
    assert sess.calls[1]["headers"] == {"PAYMENT-SIGNATURE": "signed"}


def test_svm_paid_get_refuses_expensive_or_non_solana(monkeypatch):
    pricey = SimpleNamespace(network=SOL_OFFER.network, amount="20000")
    for http in (_Http([BASE_OFFER]), _Http([pricey])):
        sess = _Session([_Resp(402)])
        _patch(monkeypatch, sess, http)
        assert x402_fetch._blocking_paid_get_svm("https://x/u", None, "k", 10_000, 5) is None
        assert http.created == 0 and len(sess.calls) == 1        # never signed, never paid


def test_svm_paid_get_refuses_payload_that_drifts_to_evm(monkeypatch):
    sess = _Session([_Resp(402)])
    http = _Http([SOL_OFFER], accepted=BASE_OFFER)
    _patch(monkeypatch, sess, http)
    assert x402_fetch._blocking_paid_get_svm("https://x/u", None, "k", 10_000, 5) is None
    assert len(sess.calls) == 1


def test_svm_paid_get_non_402_and_missing_key(monkeypatch):
    sess = _Session([_Resp(200, {})])
    _patch(monkeypatch, sess, _Http([SOL_OFFER]))
    assert x402_fetch._blocking_paid_get_svm("https://x/u", None, "k", 10_000, 5) is None
    assert asyncio.run(x402_fetch.paid_get_json_svm("https://x/u", private_key=None)) is None


# ── provider helpers ──────────────────────────────────────────────────────

def test_onchain_request_is_one_call_for_both_mints():
    url, params = sol_treasury.onchain_request()
    assert url.startswith(config.SOL_ONCHAIN_X402_URL)
    assert url.endswith(",".join(t["mint"] for t in config.SOL_TOKENIZED_SHARES))
    assert params["include_24hr_vol"] == "true" and params["include_total_reserve_in_usd"] == "true"


def test_parse_onchain_prices_case_insensitive():
    body = json.loads((FIX / "cg_onchain_token_price.json").read_text())
    mints = [t["mint"] for t in config.SOL_TOKENIZED_SHARES]
    out = sol_treasury.parse_onchain_prices(body, mints)
    assert out[mints[0]]["price"] == pytest.approx(3.7306100563)
    assert out[mints[1]]["liquidity_usd"] == pytest.approx(65888.67, rel=1e-6)
    lower = {"data": {"attributes": {"token_prices": {mints[0].lower(): "1.5"}}}}
    assert sol_treasury.parse_onchain_prices(lower, mints)[mints[0]]["price"] == 1.5
    assert sol_treasury.parse_onchain_prices(None, mints) == {}


def test_token_account_balance_and_runway():
    payload = {"result": {"value": [
        {"account": {"data": {"parsed": {"info": {"tokenAmount": {"uiAmount": 0.15}}}}}},
        {"account": {"data": {"parsed": {"info": {"tokenAmount": {"uiAmount": 0.05}}}}}},
    ]}}
    assert sol_treasury.parse_token_accounts_balance(payload) == pytest.approx(0.2)
    assert sol_treasury.parse_token_accounts_balance({"error": {}}) is None
    assert sol_treasury.runway_days(0.2) == pytest.approx(20.0)


def test_tx_cache_refetches_once_per_utc_day(tmp_path, monkeypatch):
    path = tmp_path / "tx.json"
    calls = []

    async def fake_fetch(ids, coin, a=None):
        calls.append(1)
        return {e: [{"date": 1, "type": "buy"}] for e in ids}

    monkeypatch.setattr(coingecko, "fetch_treasury_transactions", fake_fetch)
    asyncio.run(sol_treasury.fetch_transactions_cached({}, today_iso="2026-12-02", path=path))
    asyncio.run(sol_treasury.fetch_transactions_cached({}, today_iso="2026-12-02", path=path))
    assert len(calls) == 1
    asyncio.run(sol_treasury.fetch_transactions_cached({}, today_iso="2026-12-03", path=path))
    assert len(calls) == 2
