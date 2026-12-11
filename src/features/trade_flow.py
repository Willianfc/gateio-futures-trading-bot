from typing import Any

from market.trades import TradeFlow


def compute_trade_flow_features(flow: TradeFlow) -> dict[str, Any]:
    stats = flow.stats()
    out: dict[str, Any] = {}
    out.update(stats)
    out["cvd_slope"] = flow.cvd_slope(lookback=20)
    out["flow_strength"] = abs(stats["buy_sell_ratio"] - 0.5) * 2  # 0 to 1
    return out
