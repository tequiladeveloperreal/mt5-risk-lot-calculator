"""Optional helper: read live market and account data from a running MetaTrader 5 terminal.

Requires the official `MetaTrader5` package (Windows) and a terminal that is open
and logged in. The core and plan modules do not depend on this one.

`mt5` can be injected (any object with the same methods) so the logic is testable
without a terminal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from .core import SymbolSpec


@dataclass(frozen=True)
class MarketState:
    symbol: str
    bid: float
    ask: float
    spec: SymbolSpec
    equity: float
    free_margin: float
    margin_per_lot_buy: Optional[float]
    margin_per_lot_sell: Optional[float]
    tick_time: int  # server timestamp of the last tick (seconds)


def _load_mt5() -> Any:
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Install the MetaTrader5 package (Windows only): pip install MetaTrader5") from exc
    return mt5


def fetch_market_state(symbol: str, mt5: Any = None) -> MarketState:
    mt5 = mt5 or _load_mt5()
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")
    try:
        info = mt5.symbol_info(symbol)
        if info is None:
            raise RuntimeError(f"Symbol not found: {symbol}")
        if not info.visible and not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"Could not select symbol: {symbol}")

        tick = mt5.symbol_info_tick(symbol)
        if tick is None or tick.bid <= 0 or tick.ask <= 0:
            raise RuntimeError(f"No valid quote for {symbol} (market closed or no data)")

        account = mt5.account_info()
        if account is None:
            raise RuntimeError(f"account_info() failed: {mt5.last_error()}")

        # Prefer the loss-side tick value: it is the one that applies when a stop is hit.
        tick_value = getattr(info, "trade_tick_value_loss", 0.0) or info.trade_tick_value
        tick_value_profit = getattr(info, "trade_tick_value_profit", 0.0) or None
        spec = SymbolSpec(
            tick_size=info.trade_tick_size,
            tick_value=tick_value,
            volume_min=info.volume_min,
            volume_max=info.volume_max,
            volume_step=info.volume_step,
            tick_value_profit=tick_value_profit,
        )

        # order_calc_margin returns None when it cannot calculate; the caller then skips the margin cap.
        m_buy = mt5.order_calc_margin(mt5.ORDER_TYPE_BUY, symbol, 1.0, tick.ask)
        m_sell = mt5.order_calc_margin(mt5.ORDER_TYPE_SELL, symbol, 1.0, tick.bid)

        return MarketState(
            symbol=symbol,
            bid=tick.bid,
            ask=tick.ask,
            spec=spec,
            equity=account.equity,
            free_margin=account.margin_free,
            margin_per_lot_buy=m_buy,
            margin_per_lot_sell=m_sell,
            tick_time=int(getattr(tick, "time", 0)),
        )
    finally:
        mt5.shutdown()


def mt5_loss_per_lot(symbol: str, side: str, entry: float, stop: float, mt5: Any = None) -> Optional[float]:
    """Ask MT5 itself what 1.0 lot loses between entry and stop (price part only, no commission).

    Used as a cross-check of our own tick maths. Returns None if MT5 cannot calculate it.
    """
    mt5 = mt5 or _load_mt5()
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")
    try:
        action = mt5.ORDER_TYPE_BUY if side == "buy" else mt5.ORDER_TYPE_SELL
        value = mt5.order_calc_profit(action, symbol, 1.0, entry, stop)
        return None if value is None else abs(value)
    finally:
        mt5.shutdown()


def symbol_spec_from_mt5(symbol: str, mt5: Any = None) -> SymbolSpec:
    """Kept from v0.1: just the contract spec."""
    return fetch_market_state(symbol, mt5=mt5).spec
