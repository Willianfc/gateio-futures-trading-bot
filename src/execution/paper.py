import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from config import Settings
from exchange.contracts import PerpContract
from risk.position_size import calculate_position_size
from strategy.signal import Direction, Signal

logger = logging.getLogger(__name__)


class PaperBroker:
    def __init__(self, settings: Settings, contracts: dict[str, PerpContract]):
        self.settings = settings
        self.contracts = contracts
        self.positions: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.fees_total = 0.0
        # Real order book top per symbol: {sym: (best_bid, best_ask)}
        self.book_prices: dict[str, tuple[float, float]] = {}
        self._lock = asyncio.Lock()
        self._order_counter = 0

    async def update_book_prices(self, snapshots: dict[str, dict[str, Any]]):
        for sym, snap in snapshots.items():
            bid = snap.get("best_bid") or 0.0
            ask = snap.get("best_ask") or 0.0
            if bid > 0 and ask > 0:
                self.book_prices[sym] = (bid, ask)

    def _fill_price(self, symbol: str, side: str, fallback: float) -> float:
        # Realistic market order fill: buy at ask, sell at bid (real spread cost)
        bid, ask = self.book_prices.get(symbol, (0.0, 0.0))
        if side == "buy" and ask > 0:
            return ask
        if side == "sell" and bid > 0:
            return bid
        return fallback

    async def open_position(self, signal: Signal) -> dict[str, Any]:
        contract = self.contracts.get(signal.contract)
        if not contract:
            raise ValueError(f"Unknown contract {signal.contract}")

        async with self._lock:
            # Check max positions
            open_count = len([p for p in self.positions if p["status"] == "open"])
            if open_count >= self.settings.max_positions:
                return {"status": "rejected", "reason": "max_positions_reached"}

            self._order_counter += 1
            order_id = f"paper_{self._order_counter}"
            side = "buy" if signal.direction == Direction.LONG else "sell"

            # Fill at real book top: buy at ask, sell at bid (spread = real cost)
            fill_price = self._fill_price(signal.contract, side, signal.entry_price)
            multiplier = contract.quanto_multiplier or 1.0
            notional = signal.size * fill_price * multiplier
            fee = notional * 0.0005  # 0.05% taker fee on notional

            position = {
                "id": f"pos_{order_id}",
                "order_id": order_id,
                "contract": signal.contract,
                "direction": signal.direction.value,
                "side": side,
                "entry_price": fill_price,
                "size": signal.size,
                "margin": signal.margin,
                "leverage": signal.leverage,
                "stop_price": signal.stop_price,
                "tp1": signal.tp1,
                "tp2": signal.tp2,
                "tp3": signal.tp3,
                "status": "open",
                "opened_at": datetime.now(timezone.utc).isoformat(),
                "unrealized_pnl": 0.0,
                "realized_pnl": 0.0,
                "fees": fee,
                "funding": 0.0,
            }
            self.positions.append(position)
            self.orders.append({
                "id": order_id,
                "contract": signal.contract,
                "side": side,
                "size": signal.size,
                "price": fill_price,
                "status": "filled",
                "created_at": position["opened_at"],
            })
            self.fills.append({
                "order_id": order_id,
                "contract": signal.contract,
                "side": side,
                "size": signal.size,
                "price": fill_price,
                "fee": fee,
            })
            self.fees_total += fee

            return {
                "status": "filled",
                "order_id": order_id,
                "position_id": position["id"],
                "fill_price": fill_price,
                "size": signal.size,
                "fee": fee,
                "position": position,
            }

    async def close_position(self, position: dict[str, Any], reason: str, current_price: float | None = None) -> dict[str, Any]:
        async with self._lock:
            if position.get("status") != "open":
                return {"status": "already_closed"}

            direction = position["direction"]
            # Close fills on the opposite book side: long sells at bid, short buys at ask
            close_side = "sell" if direction.upper() == "LONG" else "buy"
            fallback = current_price or position["entry_price"]
            exit_price = self._fill_price(position["contract"], close_side, fallback)
            size = position["size"]
            margin = position["margin"]
            leverage = position["leverage"]
            entry_price = position["entry_price"]
            contract = self.contracts.get(position["contract"])
            multiplier = contract.quanto_multiplier if contract else 1.0

            if direction.upper() == "LONG":
                gross_pnl = (exit_price - entry_price) * size * multiplier
            else:
                gross_pnl = (entry_price - exit_price) * size * multiplier

            entry_fee = position.get("fees", 0.0)  # taker fee paid at open
            exit_fee = size * exit_price * multiplier * 0.0005  # 0.05% taker
            total_fees = entry_fee + exit_fee
            funding = position.get("funding", 0.0)
            net_pnl = gross_pnl - total_fees - funding

            position.update({
                "status": "closed",
                "exit_price": exit_price,
                "closed_at": datetime.now(timezone.utc).isoformat(),
                "close_reason": reason,
                "gross_pnl": gross_pnl,
                "fees": total_fees,
                "funding": funding,
                "net_pnl": net_pnl,
                "realized_pnl": net_pnl,
            })
            self.fees_total += exit_fee

            return {
                "status": "closed",
                "position_id": position["id"],
                "exit_price": exit_price,
                "gross_pnl": gross_pnl,
                "fees": total_fees,
                "funding": funding,
                "net_pnl": net_pnl,
                "reason": reason,
            }

    async def get_open_positions(self) -> list[dict[str, Any]]:
        async with self._lock:
            return [p for p in self.positions if p["status"] == "open"]

    async def recover_positions(self, rows: list[dict[str, Any]]):
        # Restart recovery for paper mode: SQLite is the source of truth
        # (exchange knows nothing about paper positions)
        async with self._lock:
            open_ids = {p.get("id") for p in self.positions if p.get("status") == "open"}
            for row in rows:
                if row.get("id") in open_ids:
                    continue
                opened_at = row.get("opened_at")
                if isinstance(opened_at, (int, float)):
                    opened_at = datetime.fromtimestamp(opened_at, timezone.utc).isoformat()
                self.positions.append({
                    "id": row.get("id"),
                    "contract": row["contract"],
                    "direction": row["direction"],
                    "side": "buy" if str(row["direction"]).upper() == "LONG" else "sell",
                    "entry_price": row["entry_price"],
                    "size": row["size"],
                    "margin": row["margin"],
                    "leverage": row["leverage"],
                    "stop_price": row.get("stop_price", 0),
                    "tp1": row.get("tp1", 0),
                    "tp2": row.get("tp2", 0),
                    "tp3": row.get("tp3", 0),
                    "status": "open",
                    "opened_at": opened_at,
                    "unrealized_pnl": 0.0,
                    "realized_pnl": 0.0,
                    "fees": 0.0,
                    "funding": 0.0,
                })
            if rows:
                logger.info(f"Recovered {len(rows)} open paper position(s) from database")

    async def get_balance(self) -> float:
        return self.settings.total_capital_usd

    async def update_prices(self, prices: dict[str, float]):
        async with self._lock:
            for pos in self.positions:
                if pos["status"] != "open":
                    continue
                price = prices.get(pos["contract"], pos["entry_price"])
                direction = pos["direction"]
                size = pos["size"]
                entry = pos["entry_price"]
                multiplier = 1.0
                contract = self.contracts.get(pos["contract"])
                if contract:
                    multiplier = contract.quanto_multiplier

                if direction.upper() == "LONG":
                    pos["unrealized_pnl"] = (price - entry) * size * multiplier
                else:
                    pos["unrealized_pnl"] = (entry - price) * size * multiplier
                pos["current_price"] = price
