import logging

from risk.stop import round_price_sig

logger = logging.getLogger(__name__)


def calculate_targets(
    entry: float, stop: float, direction: str, data: dict | None = None,
    min_move_pct: float = 0.0,
) -> tuple[float, float, float]:
    """Return (tp1, tp2, tp3) prices.

    min_move_pct enforces a floor on TP1 distance (% of entry) so the
    target covers round-trip fees instead of exiting net-negative.
    """
    atr = data.get("atr", 0.0) if data else 0.0
    if atr <= 0:
        atr = abs(entry - stop) * 0.5

    tp1_dist = max(atr * 1.0, entry * min_move_pct / 100)
    if direction.upper() == "LONG":
        tp1 = entry + tp1_dist
        tp2 = entry + max(atr * 2.0, tp1_dist * 2.0)
        tp3 = entry + max(atr * 3.0, tp1_dist * 3.0)
    else:
        tp1 = entry - tp1_dist
        tp2 = entry - max(atr * 2.0, tp1_dist * 2.0)
        tp3 = entry - max(atr * 3.0, tp1_dist * 3.0)

    return round_price_sig(tp1), round_price_sig(tp2), round_price_sig(tp3)
