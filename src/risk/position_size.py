import logging
from typing import Any

from config import Settings
from exchange.contracts import PerpContract

logger = logging.getLogger(__name__)


def calculate_position_size(
    margin_usd: float,
    leverage: int,
    contract: PerpContract,
    entry_price: float,
    stop_price: float,
    direction: str,
) -> tuple[int, float, float]:
    """Return (size_contracts, actual_margin_usd, expected_risk_usd)."""
    if entry_price <= 0 or contract.quanto_multiplier <= 0:
        return 0, 0.0, 0.0

    notional_usd = margin_usd * leverage
    raw_size = notional_usd / (entry_price * contract.quanto_multiplier)

    # Step and min size
    size = (int(raw_size / contract.order_size_step)) * contract.order_size_step
    size = max(size, contract.order_size_min)

    # Actual margin required for this size
    actual_notional = size * entry_price * contract.quanto_multiplier
    actual_margin = actual_notional / leverage

    # Risk to stop
    if stop_price <= 0:
        expected_risk = actual_margin  # worst case
    else:
        if direction.upper() == "LONG":
            stop_distance_pct = (entry_price - stop_price) / entry_price
        else:
            stop_distance_pct = (stop_price - entry_price) / entry_price
        expected_risk = actual_notional * stop_distance_pct

    return size, round(actual_margin, 6), round(expected_risk, 6)


def validate_position_size(
    size: int,
    margin: float,
    expected_risk: float,
    contract: PerpContract,
    settings: Settings,
) -> tuple[bool, str]:
    if size < contract.order_size_min:
        return False, f"size {size} below min {contract.order_size_min}"
    if margin > settings.margin_per_position_usd * 1.05:
        return False, f"margin {margin} exceeds allowed {settings.margin_per_position_usd}"
    if expected_risk > settings.max_position_loss_usd * 1.05:
        return False, f"risk {expected_risk} exceeds max {settings.max_position_loss_usd}"
    return True, "ok"
