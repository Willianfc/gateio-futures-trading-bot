from config import Settings
from exchange.contracts import PerpContract
from market.orderbook import OrderBook


def check_liquidity(
    contract: PerpContract,
    orderbook: OrderBook,
    mark_price: float,
    settings: Settings,
) -> tuple[bool, dict[str, float], str]:
    diagnostics: dict[str, float] = {}
    reasons: list[str] = []

    spread_pct = orderbook.spread_pct() * 100
    diagnostics["spread_pct"] = spread_pct
    if spread_pct > settings.max_spread_pct * 100:
        reasons.append(f"spread {spread_pct:.4f}% > {settings.max_spread_pct*100:.4f}%")

    bid_depth_01 = orderbook.depth("bid", 0.001, mark_price)
    ask_depth_01 = orderbook.depth("ask", 0.001, mark_price)
    avg_depth_contracts = (bid_depth_01 + ask_depth_01) / 2
    avg_depth_usd = avg_depth_contracts * mark_price * contract.quanto_multiplier
    diagnostics["book_depth_usd"] = avg_depth_usd
    diagnostics["bid_depth_usd"] = bid_depth_01 * mark_price * contract.quanto_multiplier
    diagnostics["ask_depth_usd"] = ask_depth_01 * mark_price * contract.quanto_multiplier
    if avg_depth_usd < settings.min_book_depth_usd:
        reasons.append(f"book depth ${avg_depth_usd:,.0f} < ${settings.min_book_depth_usd:,.0f}")

    diagnostics["volume_24h"] = contract.volume_24h_usd
    if contract.volume_24h_usd < settings.min_24h_volume_usd:
        reasons.append(
            f"24h volume ${contract.volume_24h_usd:,.0f} < ${settings.min_24h_volume_usd:,.0f}"
        )

    if orderbook.is_stale():
        reasons.append("orderbook stale")

    slippage = estimate_slippage(orderbook, settings.margin_per_position_usd * settings.default_leverage, mark_price, contract)
    diagnostics["slippage_pct"] = slippage * 100
    if slippage > settings.max_expected_slippage_pct:
        reasons.append(f"estimated slippage {slippage*100:.3f}% > {settings.max_expected_slippage_pct*100:.3f}%")

    ok = len(reasons) == 0
    return ok, diagnostics, "; ".join(reasons)


def estimate_slippage(
    orderbook: OrderBook,
    notional_usd: float,
    mark_price: float,
    contract: PerpContract,
) -> float:
    if mark_price <= 0:
        return 1.0
    contracts_needed = notional_usd / (mark_price * contract.quanto_multiplier)
    mid = orderbook.mid_price()
    if mid <= 0:
        return 1.0

    remaining = contracts_needed
    cost = 0.0
    contracts_filled = 0.0

    for price, size in sorted(orderbook.asks.items()):
        take = min(size, remaining)
        cost += take * price
        contracts_filled += take
        remaining -= take
        if remaining <= 0:
            break

    if contracts_filled == 0:
        return 1.0

    avg_fill = cost / contracts_filled
    slippage = abs(avg_fill - mid) / mid
    return slippage
