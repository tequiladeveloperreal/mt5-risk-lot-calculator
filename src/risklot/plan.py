"""Cost-aware position sizing (v0.2).

Differences from the plain calculator in core.py:

* A BUY enters at the ASK and its stop is triggered when the BID reaches the stop.
  A SELL enters at the BID and its stop is triggered when the ASK reaches the stop.
  Measuring the stop distance from the real entry price therefore already includes
  the spread. Measuring it from the chart price (bid) would under-count it.
* Commission (per lot, round turn) and an optional slippage allowance (in ticks)
  are added to the loss per lot, so the lot shrinks accordingly.
* Optional margin cap: the lot never exceeds what your free margin allows.
* Optional take profit: returns the net reward:risk after costs and the win rate
  you need just to break even.

Sizing is still PLANNED loss. Real slippage, gaps and requotes can exceed it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Optional

from .core import SymbolSpec, _d, _floor_to_step


@dataclass(frozen=True)
class TradePlan:
    side: str
    lot: float                       # 0.0 means "do not trade"
    entry: float                     # ask for buy, bid for sell
    stop: float
    take_profit: Optional[float]
    stop_distance: float             # |entry - stop| in price units
    spread: float                    # ask - bid in price units
    spread_pct_of_stop: float        # spread as % of the stop distance
    risk_target: float               # account currency you asked to risk
    risk_actual: float               # planned loss at `lot`, costs included (<= target)
    loss_per_lot: float              # planned loss for 1.0 lot at the stop, costs included
    profit_per_lot: Optional[float]  # net gain for 1.0 lot at the TP, costs included
    net_rr: Optional[float]          # profit_per_lot / loss_per_lot
    breakeven_win_rate: Optional[float]  # in percent
    notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def size_position(
    balance: float,
    risk_pct: float,
    side: str,
    bid: float,
    ask: float,
    stop: float,
    spec: SymbolSpec,
    take_profit: Optional[float] = None,
    commission_per_lot: float = 0.0,
    slippage_ticks: float = 0.0,
    free_margin: Optional[float] = None,
    margin_per_lot: Optional[float] = None,
    margin_usage: float = 0.8,
    max_spread_pct: float = 10.0,
) -> TradePlan:
    """Return the largest lot whose planned loss (costs included) stays within risk_pct.

    commission_per_lot: round-turn commission for 1.0 lot, in account currency.
    slippage_ticks:     ticks of slippage you allow for per fill (applied on the stop
                        fill, and deducted from the take-profit fill).
    free_margin / margin_per_lot: provide both to cap the lot by margin.
    margin_usage:       fraction of free margin you are willing to use (default 0.8).
    max_spread_pct:     warn when the spread exceeds this % of the stop distance.
    """
    side = side.lower()
    if side not in ("buy", "sell"):
        raise ValueError("side must be 'buy' or 'sell'")
    if balance <= 0:
        raise ValueError("balance must be > 0")
    if not (0 < risk_pct <= 100):
        raise ValueError("risk_pct must be in (0, 100]")
    if bid <= 0 or ask <= 0 or ask < bid:
        raise ValueError("need bid > 0, ask > 0 and ask >= bid")
    if commission_per_lot < 0 or slippage_ticks < 0:
        raise ValueError("commission_per_lot and slippage_ticks must be >= 0")
    if (free_margin is None) != (margin_per_lot is None):
        raise ValueError("provide both free_margin and margin_per_lot, or neither")
    if margin_per_lot is not None and (margin_per_lot <= 0 or free_margin < 0):
        raise ValueError("margin_per_lot must be > 0 and free_margin >= 0")
    if not (0 < margin_usage <= 1):
        raise ValueError("margin_usage must be in (0, 1]")
    if spec.tick_size <= 0 or spec.tick_value <= 0:
        raise ValueError("tick_size and tick_value must be > 0")
    if spec.volume_step <= 0 or spec.volume_min <= 0 or spec.volume_max < spec.volume_min:
        raise ValueError("invalid volume limits")

    if side == "buy":
        if not stop < bid:
            raise ValueError("for a buy the stop must be below the bid")
        if take_profit is not None and not take_profit > ask:
            raise ValueError("for a buy the take profit must be above the ask")
        entry = ask
        d_dist_stop = _d(entry) - _d(stop)
        d_dist_tp = (_d(take_profit) - _d(entry)) if take_profit is not None else None
    else:
        if not stop > ask:
            raise ValueError("for a sell the stop must be above the ask")
        if take_profit is not None and not take_profit < bid:
            raise ValueError("for a sell the take profit must be below the bid")
        entry = bid
        d_dist_stop = _d(stop) - _d(entry)
        d_dist_tp = (_d(entry) - _d(take_profit)) if take_profit is not None else None

    d_tick = _d(spec.tick_size)
    d_tv_loss = _d(spec.tick_value)
    d_tv_profit = _d(spec.tick_value_profit if spec.tick_value_profit else spec.tick_value)
    d_comm = _d(commission_per_lot)
    d_slip = _d(slippage_ticks) * d_tv_loss
    d_step, d_min, d_max = _d(spec.volume_step), _d(spec.volume_min), _d(spec.volume_max)

    loss_per_lot = (d_dist_stop / d_tick) * d_tv_loss + d_comm + d_slip
    risk_target = _d(balance) * _d(risk_pct) / Decimal(100)
    raw_lot = risk_target / loss_per_lot
    lot = _floor_to_step(raw_lot, d_step)

    notes: List[str] = []
    warnings: List[str] = []

    if lot > d_max:
        lot = _floor_to_step(d_max, d_step)
        notes.append("capped_at_volume_max")

    if free_margin is not None:
        max_by_margin = _floor_to_step(_d(free_margin) * _d(margin_usage) / _d(margin_per_lot), d_step)
        if lot > max_by_margin:
            lot = max_by_margin
            notes.append("limited_by_margin")

    if lot < d_min:
        # Never round UP to the minimum lot: that would risk more than requested.
        if "limited_by_margin" in notes:
            notes.append("below_volume_min: not enough free margin for the minimum lot")
        else:
            notes.append("below_volume_min: minimum lot would risk more than the target")
        lot = Decimal(0)

    spread = _d(ask) - _d(bid)
    spread_pct = float(spread / d_dist_stop * Decimal(100))
    if spread_pct > max_spread_pct:
        warnings.append(
            f"spread is {spread_pct:.1f}% of the stop distance (limit {max_spread_pct:g}%): "
            "costs eat too much of the trade"
        )

    profit_per_lot = net_rr = breakeven = None
    if d_dist_tp is not None:
        d_profit = (d_dist_tp / d_tick) * d_tv_profit - d_comm - d_slip
        profit_per_lot = float(d_profit)
        if d_profit <= 0:
            warnings.append("take profit does not cover costs: net profit would be zero or negative")
        else:
            net_rr = float(d_profit / loss_per_lot)
            breakeven = float(loss_per_lot / (loss_per_lot + d_profit) * Decimal(100))

    return TradePlan(
        side=side,
        lot=float(lot),
        entry=entry,
        stop=stop,
        take_profit=take_profit,
        stop_distance=float(d_dist_stop),
        spread=float(spread),
        spread_pct_of_stop=spread_pct,
        risk_target=float(risk_target),
        risk_actual=float(lot * loss_per_lot),
        loss_per_lot=float(loss_per_lot),
        profit_per_lot=profit_per_lot,
        net_rr=net_rr,
        breakeven_win_rate=breakeven,
        notes=notes,
        warnings=warnings,
    )
