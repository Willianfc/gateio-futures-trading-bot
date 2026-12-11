import logging
from typing import Any

from config import Settings
from strategy.signal import Direction

logger = logging.getLogger(__name__)


def round_price_sig(price: float) -> float:
    """Round to 8 significant digits — works for both $100k and $0.0000045 prices."""
    if price <= 0:
        return price
    return float(f"{price:.8g}")


def calculate_stop(data: dict[str, Any], direction: str, settings: Settings) -> float:
    """Calculate technical stop price."""
    price = data.get("close", 0.0)
    atr = data.get("atr", 0.0)
    atr_pct = data.get("atr_pct", 0.0)
    if price <= 0 or atr <= 0:
        return 0.0

    # Default ATR multiplier
    atr_mult = 1.5

    # Swing-based adjustment using recent range
    recent_low = data.get("low_recent", price)
    recent_high = data.get("high_recent", price)
    if isinstance(recent_low, (int, float)) and recent_low > 0:
        pass
    else:
        recent_low = price
        recent_high = price

    if direction.upper() == Direction.LONG.value:
        stop = price - (atr * atr_mult)
        # Don't put stop below recent swing low by too much
        stop = max(stop, recent_low * 0.998)
    else:
        stop = price + (atr * atr_mult)
        stop = min(stop, recent_high * 1.002)

    return round_price_sig(stop)


def check_technical_invalidation(data: dict[str, Any], direction: str, entry_price: float) -> bool:
    """Return True if setup is invalidated."""
    if direction.upper() == Direction.LONG.value:
        # EMA cross bearish or price breaks below EMA21 by more than ATR
        if data.get("ema9", 0) < data.get("ema21", 0) and data.get("ema21", 0) < data.get("ema9_prev", 0):
            return True
        if data.get("close", entry_price) < entry_price * 0.99 and data.get("macd_histogram", 0) < 0:
            return True
    else:
        if data.get("ema9", 0) > data.get("ema21", 0) and data.get("ema21", 0) > data.get("ema9_prev", 0):
            return True
        if data.get("close", entry_price) > entry_price * 1.01 and data.get("macd_histogram", 0) > 0:
            return True
    return False
