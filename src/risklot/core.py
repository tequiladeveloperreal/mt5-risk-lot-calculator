"""Core position-sizing logic. Pure Python, no dependencies.

The one rule this module never breaks: the lot size is rounded DOWN to the
broker's volume step, never up. If the minimum lot would risk more than the
requested percentage, the result is 0.0 and the reason says why.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Optional


@dataclass(frozen=True)
class SymbolSpec:
    """Broker contract data needed to size a position.

    tick_size:   smallest price increment (MT5: trade_tick_size)
    tick_value:  account-currency P/L of one tick for ONE lot (MT5: trade_tick_value_loss
                 if available, else trade_tick_value)
    volume_min / volume_max / volume_step: lot limits of the symbol
    """

    tick_size: float
    tick_value: float
    volume_min: float
    volume_max: float
    volume_step: float
    tick_value_profit: Optional[float] = None  # MT5: trade_tick_value_profit; None = use tick_value


@dataclass(frozen=True)
class LotResult:
    lot: float                  # final lot size (0.0 means "do not trade")
    raw_lot: float              # unrounded lot that would risk exactly the target
    risk_target: float          # account currency you asked to risk
    risk_actual: float          # account currency actually risked at `lot` (<= target)
    stop_distance: float        # |entry - stop| in price units
    stop_ticks: float           # stop distance expressed in ticks
    reason: Optional[str] = None  # None when OK; otherwise why lot is 0 or capped


def _d(x: float) -> Decimal:
    return Decimal(str(x))


def _floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    steps = (value / step).to_integral_value(rounding=ROUND_FLOOR)
    return steps * step


def calculate_lot(
    balance: float,
    risk_pct: float,
    entry: float,
    stop: float,
    spec: SymbolSpec,
) -> LotResult:
    """Return the largest lot whose loss at `stop` does not exceed risk_pct of balance.

    `balance` is whatever base you size from (balance or equity: your choice,
    but be consistent with your prop firm's rules).

    Slippage, spread, commissions and gaps can make the real loss larger than
    `risk_actual`. This function sizes the planned loss only.
    """
    if balance <= 0:
        raise ValueError("balance must be > 0")
    if not (0 < risk_pct <= 100):
        raise ValueError("risk_pct must be in (0, 100]")
    if entry == stop:
        raise ValueError("entry and stop must differ")
    if spec.tick_size <= 0 or spec.tick_value <= 0:
        raise ValueError("tick_size and tick_value must be > 0")
    if spec.volume_step <= 0 or spec.volume_min <= 0 or spec.volume_max < spec.volume_min:
        raise ValueError("invalid volume limits")

    d_balance, d_risk = _d(balance), _d(risk_pct)
    d_tick, d_tick_val = _d(spec.tick_size), _d(spec.tick_value)
    d_step, d_min, d_max = _d(spec.volume_step), _d(spec.volume_min), _d(spec.volume_max)

    risk_target = d_balance * d_risk / Decimal(100)
    distance = abs(_d(entry) - _d(stop))
    ticks = distance / d_tick
    loss_per_lot = ticks * d_tick_val          # account currency lost per 1.0 lot at the stop
    raw_lot = risk_target / loss_per_lot

    lot = _floor_to_step(raw_lot, d_step)
    reason: Optional[str] = None

    if lot > d_max:
        lot = _floor_to_step(d_max, d_step)
        reason = "capped_at_volume_max"

    if lot < d_min:
        # Never round UP to the minimum lot: that would risk more than requested.
        lot = Decimal(0)
        reason = "below_volume_min: minimum lot would risk more than the target"

    risk_actual = lot * loss_per_lot

    return LotResult(
        lot=float(lot),
        raw_lot=float(raw_lot),
        risk_target=float(risk_target),
        risk_actual=float(risk_actual),
        stop_distance=float(distance),
        stop_ticks=float(ticks),
        reason=reason,
    )
