"""Command line interface: `risklot` or `python -m risklot.cli`."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from typing import Any, List, Optional

from .core import SymbolSpec
from .plan import size_position


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="risklot",
        description="Fixed-risk lot size calculator with spread, commission and margin (rounds DOWN, never up).",
    )
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--risk", type=float, required=True, help="Risk per trade, in percent (e.g. 0.25)")
    p.add_argument("--stop", type=float, required=True, help="Stop loss price")
    p.add_argument("--tp", type=float, help="Take profit price (optional)")
    p.add_argument("--balance", type=float, help="Balance or equity to size from (live mode defaults to equity)")

    live = p.add_argument_group("live mode (reads quote, spec, equity and margin from a running MT5 terminal)")
    live.add_argument("--symbol", help="Symbol name, e.g. XAUUSD. Enables live mode.")

    manual = p.add_argument_group("manual mode (no MT5 needed)")
    manual.add_argument("--bid", type=float)
    manual.add_argument("--ask", type=float)
    manual.add_argument("--tick-size", type=float)
    manual.add_argument("--tick-value", type=float, help="Account-currency loss per tick for 1.0 lot")
    manual.add_argument("--vol-min", type=float, default=0.01)
    manual.add_argument("--vol-max", type=float, default=100.0)
    manual.add_argument("--vol-step", type=float, default=0.01)
    manual.add_argument("--free-margin", type=float)
    manual.add_argument("--margin-per-lot", type=float)

    costs = p.add_argument_group("costs and limits")
    costs.add_argument("--commission", type=float, default=0.0, help="Round-turn commission per 1.0 lot, account currency")
    costs.add_argument("--commission-auto", action="store_true",
                       help="Live mode only: average the commission you really paid on this symbol (last 90 days)")
    costs.add_argument("--magic", type=int, help="With --commission-auto: only count this bot's magic number")
    costs.add_argument("--slippage-ticks", type=float, default=0.0, help="Slippage allowance per fill, in ticks")
    costs.add_argument("--margin-usage", type=float, default=0.8, help="Fraction of free margin you allow (default 0.8)")
    costs.add_argument("--max-spread-pct", type=float, default=10.0, help="Warn above this spread, %% of stop distance")
    p.add_argument("--json", action="store_true", help="Print the result as JSON (handy for bots)")
    return p


def main(argv: Optional[List[str]] = None, mt5: Any = None) -> int:
    args = build_parser().parse_args(argv)

    free_margin = args.free_margin
    margin_per_lot = args.margin_per_lot
    stale_note = None
    commission = args.commission
    cross_check = None

    if args.commission_auto and not args.symbol:
        print("--commission-auto needs --symbol (live mode).", file=sys.stderr)
        return 2

    if args.symbol:
        from .mt5_helper import fetch_market_state

        try:
            st = fetch_market_state(args.symbol, mt5=mt5)
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        bid, ask, spec = st.bid, st.ask, st.spec
        balance = args.balance if args.balance else st.equity
        mpl = st.margin_per_lot_buy if args.side == "buy" else st.margin_per_lot_sell
        if free_margin is None and margin_per_lot is None and mpl:
            free_margin, margin_per_lot = st.free_margin, mpl
        stale_note = "Quote read live from MT5. If the market is closed the price may be stale."
        if args.commission_auto:
            from .commission import commission_for_symbol

            try:
                commission = commission_for_symbol(mt5, args.symbol, magic=args.magic)
            except RuntimeError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            stale_note += f" Commission {commission:.2f} per lot taken from your trade history."
    else:
        needed = (args.bid, args.ask, args.tick_size, args.tick_value, args.balance)
        if any(v is None for v in needed):
            print("Manual mode needs --balance, --bid, --ask, --tick-size and --tick-value "
                  "(or use --symbol for live mode).", file=sys.stderr)
            return 2
        bid, ask, balance = args.bid, args.ask, args.balance
        spec = SymbolSpec(args.tick_size, args.tick_value, args.vol_min, args.vol_max, args.vol_step)

    try:
        plan = size_position(
            balance=balance, risk_pct=args.risk, side=args.side, bid=bid, ask=ask, stop=args.stop, spec=spec,
            take_profit=args.tp, commission_per_lot=commission, slippage_ticks=args.slippage_ticks,
            free_margin=free_margin, margin_per_lot=margin_per_lot, margin_usage=args.margin_usage,
            max_spread_pct=args.max_spread_pct,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.symbol:
        # Cross-check our tick maths against MT5's own calculation of the same move.
        from .mt5_helper import mt5_loss_per_lot

        try:
            theirs = mt5_loss_per_lot(args.symbol, args.side, plan.entry, plan.stop, mt5=mt5)
        except RuntimeError:
            theirs = None
        ours = plan.stop_distance / spec.tick_size * spec.tick_value
        if theirs:
            diff = abs(ours - theirs) / theirs * 100
            if diff > 2:
                plan.warnings.append(
                    f"my loss per lot ({ours:.2f}) differs {diff:.1f}% from MT5's own ({theirs:.2f}): "
                    "check the symbol's tick value before trusting this lot")

    if args.json:
        print(json.dumps(dataclasses.asdict(plan), indent=2))
        return 0

    print(f"Side:              {plan.side}")
    print(f"Lot size:          {plan.lot}")
    print(f"Entry (real fill): {plan.entry}   spread {plan.spread:g} ({plan.spread_pct_of_stop:.1f}% of stop)")
    print(f"Stop distance:     {plan.stop_distance:g}")
    print(f"Risk target:       {plan.risk_target:.2f}")
    print(f"Planned loss:      {plan.risk_actual:.2f}  (costs included)")
    if plan.net_rr is not None:
        print(f"Net reward:risk:   {plan.net_rr:.2f}")
        print(f"Break-even win %:  {plan.breakeven_win_rate:.1f}")
    for n in plan.notes:
        print(f"Note:              {n}")
    for w in plan.warnings:
        print(f"WARNING:           {w}")
    if stale_note:
        print(stale_note)
    print("Planned loss only. Gaps and worse-than-expected slippage can make the real loss larger.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
