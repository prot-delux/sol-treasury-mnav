"""End-to-end: the bundled demo snapshot renders a complete page offline."""
from __future__ import annotations

import re

from sol_treasury_mnav.__main__ import main
from sol_treasury_mnav.render import intro_text, render_page
from sol_treasury_mnav.section import build_sol_treasuries_context
from tests.test_sol_treasury import _fixtures


def test_demo_cli_writes_self_contained_page(tmp_path):
    out = tmp_path / "page.html"
    assert main(["--demo", "--out", str(out)]) == 0
    page = out.read_text()
    assert 'id="sol-treasuries"' in page and "mNAV After Hours" in page
    assert "solscan.io/tx/" in page and "solscan.io/account/" in page   # x402 receipt + payer wallet
    assert "data:image/svg+xml;base64," in page                       # logo inlined
    assert "{{" not in page and "{%" not in page
    assert "—" not in re.sub(r"<style>.*?</style>", "", page, flags=re.S).split("const GLOSSARY")[0]


def test_intro_has_one_cost_percentage_and_right_direction():
    lst, raw = _fixtures()
    ctx = build_sol_treasuries_context(lst, raw)
    text = intro_text(ctx)
    assert "must rise" in text and "above the current price" not in text


def test_render_refuses_empty_data():
    import pytest
    with pytest.raises(RuntimeError):
        render_page(None, None)
