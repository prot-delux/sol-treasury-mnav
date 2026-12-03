"""CLI: python -m sol_treasury_mnav [--demo] [--no-pay] [--out FILE] [--save-raw FILE]"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path

from . import config
from .fetch import fetch_all
from .render import render_page, write


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sol_treasury_mnav", description=__doc__)
    p.add_argument("--demo", action="store_true", help="render the bundled snapshot, no keys, no network")
    p.add_argument("--no-pay", action="store_true", help="live data but skip the paid x402 call")
    p.add_argument("--from-raw", type=Path, help="render a snapshot saved earlier with --save-raw")
    p.add_argument("--save-raw", type=Path, help="also save the fetched snapshot as JSON")
    p.add_argument("--out", type=Path, default=Path("out/sol-treasuries.html"))
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    if a.demo or a.from_raw:
        if a.from_raw:
            snap = json.loads(a.from_raw.read_text())
            lst, raw = snap["list"], snap["raw"]
        else:
            fx = config.PACKAGE_DIR / "fixtures"
            lst = json.loads((fx / "sol_treasury_list.json").read_text())
            raw = json.loads((fx / "sol_treasury_raw.json").read_text())
    else:
        lst, raw = asyncio.run(fetch_all(pay=not a.no_pay))
        if a.save_raw:
            write(a.save_raw, json.dumps({"list": lst, "raw": raw}, indent=1))
    out = write(a.out, render_page(lst, raw, demo=a.demo))
    print(f"Wrote {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
