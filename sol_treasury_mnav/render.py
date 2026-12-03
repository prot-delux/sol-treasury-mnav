"""Turn a raw snapshot into one self-contained HTML page."""
from __future__ import annotations

import base64
import html
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import config
from .section import build_sol_treasuries_context


def intro_text(ctx: dict[str, Any]) -> str:
    """Rule-based intro (the live site has an LLM write this; here it is
    deterministic so the repo needs no LLM key and cannot misstate a number)."""
    t = ctx["tiles"]
    parts = [f"{t['companies']} listed companies hold {t['held_str']} SOL ({t['share_str']} of circulating supply), "
             f"worth {t['value_str']} at {t['price_str']}."]
    if ctx.get("rated_count"):
        parts.append(f"Weighted mNAV is {ctx['weighted_mnav_str']}, and {ctx['below_nav_count']} of "
                     f"{ctx['rated_count']} rated companies trade below the value of the SOL they hold.")
    top = next((r for r in ctx["rows"] if r.get("avg_cost_str") and r.get("to_cost")), None)
    if top:
        kind = "an estimated" if top.get("cost_estimate") else "a reported"
        if top["to_cost"]["class"] == "neg":
            parts.append(f"{top['name']} paid {kind} {top['avg_cost_str']} per SOL, so SOL must rise "
                         f"{top['to_cost']['str']} to get back to its cost.")
        else:
            parts.append(f"{top['name']} paid {kind} {top['avg_cost_str']} per SOL, so SOL can fall "
                         f"{top['to_cost']['str']} before its holdings drop below cost.")
    return html.escape(" ".join(parts))


def _fmt_utc(iso: str | None) -> str:
    try:
        d = datetime.fromisoformat(iso)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        d = datetime.now(timezone.utc)
    return d.astimezone(timezone.utc).strftime("%-d %b %Y %H:%M UTC")


def render_page(sol_list: dict[str, Any] | None, sol_raw: dict[str, Any] | None, *, demo: bool = False) -> str:
    # The payer wallet travels with the snapshot, so a saved or demo run still
    # links the wallet that paid for its onchain prices.
    if (sol_raw or {}).get("wallet_address"):
        config.X402_SOLANA_WALLET_ADDRESS = sol_raw["wallet_address"]
    ctx = build_sol_treasuries_context(sol_list, sol_raw)
    if not ctx:
        raise RuntimeError("Not enough data to build the section (no company data or no SOL price).")
    ctx["intro_paragraph"] = intro_text(ctx)
    static = config.PACKAGE_DIR / "static"
    logo = base64.b64encode((static / "coingecko-symbol.svg").read_bytes()).decode()
    env = Environment(loader=FileSystemLoader(str(config.PACKAGE_DIR / "templates")),
                      autoescape=select_autoescape(["html", "j2"]))
    when = _fmt_utc((sol_raw or {}).get("fetched_at"))
    return env.get_template("page.html.j2").render(
        sol_treasuries=ctx, css=(static / "section.css").read_text(encoding="utf-8"),
        cg_logo=f"data:image/svg+xml;base64,{logo}", refresh_str=when, snapshot_str=when, demo=demo,
    )


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
