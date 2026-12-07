"""Work out the commission you actually pay, from your own MT5 deal history.

MT5 does not expose the commission schedule of your account type, but every closed
deal carries the commission that was charged. This module adds it up per symbol and
per magic number (so, per bot) and divides by the lots traded.

Only positions that are already closed are counted: an open position has usually
paid only half of its round-turn commission, and would drag the average down.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .mt5_helper import _load_mt5


def commission_report(
    mt5: Any = None,
    days: int = 90,
    symbol: Optional[str] = None,
    magic: Optional[int] = None,
) -> List[Dict[str, Any]]:
    mt5 = mt5 or _load_mt5()
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")
    try:
        end = datetime.now() + timedelta(days=1)
        start = end - timedelta(days=days + 1)
        deals = mt5.history_deals_get(start, end)
        if deals is None:
            raise RuntimeError(f"history_deals_get() failed: {mt5.last_error()}")
    finally:
        mt5.shutdown()

    positions: Dict[int, Dict[str, Any]] = {}
    for d in deals:
        if d.type not in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL):
            continue  # skip balance operations, credits, etc.
        if symbol and d.symbol != symbol:
            continue
        if magic is not None and d.magic != magic:
            continue
        p = positions.setdefault(d.position_id, {"symbol": d.symbol, "magic": d.magic,
                                                 "commission": 0.0, "lots_in": 0.0, "closed": False})
        p["commission"] += abs(d.commission)
        if d.entry == mt5.DEAL_ENTRY_IN:
            p["lots_in"] += d.volume
        elif d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY):
            p["closed"] = True

    groups: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for p in positions.values():
        if not p["closed"] or p["lots_in"] <= 0:
            continue
        g = groups.setdefault((p["symbol"], p["magic"]),
                              {"symbol": p["symbol"], "magic": p["magic"], "positions": 0,
                               "lots": 0.0, "commission": 0.0})
        g["positions"] += 1
        g["lots"] += p["lots_in"]
        g["commission"] += p["commission"]

    rows = []
    for g in groups.values():
        g["commission_per_lot_round_turn"] = round(g["commission"] / g["lots"], 4)
        g["lots"] = round(g["lots"], 4)
        g["commission"] = round(g["commission"], 4)
        rows.append(g)
    return sorted(rows, key=lambda r: (r["symbol"], r["magic"]))


def commission_for_symbol(mt5: Any, symbol: str, days: int = 90, magic: Optional[int] = None) -> float:
    rows = commission_report(mt5, days=days, symbol=symbol, magic=magic)
    lots = sum(r["lots"] for r in rows)
    if lots <= 0:
        raise RuntimeError(f"No closed trades for {symbol} in the last {days} days, so there is nothing to average. "
                           "Pass --commission by hand instead.")
    return sum(r["commission"] for r in rows) / lots


def main(argv: Optional[List[str]] = None, mt5: Any = None) -> int:
    p = argparse.ArgumentParser(prog="risklot-commission",
                                description="Commission per lot (round turn) from your closed MT5 trades.")
    p.add_argument("--days", type=int, default=90, help="How far back to look (default 90)")
    p.add_argument("--symbol", help="Only this symbol")
    p.add_argument("--magic", type=int, help="Only this magic number (one bot)")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        rows = commission_report(mt5, days=args.days, symbol=args.symbol, magic=args.magic)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("No closed trades found in that period.")
        return 0
    print(f"{'symbol':<10}{'magic':>12}{'trades':>8}{'lots':>10}{'paid':>10}{'per lot (round turn)':>24}")
    for r in rows:
        print(f"{r['symbol']:<10}{r['magic']:>12}{r['positions']:>8}{r['lots']:>10}"
              f"{r['commission']:>10.2f}{r['commission_per_lot_round_turn']:>24.2f}")
    print("\nUse the last column as --commission in risklot. Open positions are ignored.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
