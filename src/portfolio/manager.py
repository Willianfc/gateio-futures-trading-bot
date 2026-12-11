import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from config import Settings
from exchange.contracts import PerpContract
from execution.base import ExecutionBroker
from risk.portfolio import PortfolioRisk, PositionSnapshot
from storage.repository import Repository

logger = logging.getLogger(__name__)


class PortfolioManager:
    def __init__(
        self,
        settings: Settings,
        broker: ExecutionBroker,
        repository: Repository,
        contracts: dict[str, PerpContract],
    ):
        self.settings = settings
        self.broker = broker
        self.repository = repository
        self.contracts = contracts
        self.risk = PortfolioRisk(settings=settings)
        self.positions: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()

    async def refresh(self, prices: dict[str, float]):
        async with self._lock:
            self.positions = await self.broker.get_open_positions()
            for pos in self.positions:
                price = prices.get(pos["contract"], pos.get("entry_price", 0))
                self.risk.update_price(pos["contract"], price)

    async def open_from_signal(self, signal, telegram=None) -> dict[str, Any] | None:
        async with self._lock:
            open_count = len([p for p in self.positions if p.get("status") == "open"])
            if open_count >= self.settings.max_positions:
                return None

            if telegram:
                await telegram.send_signal(signal)

            try:
                result = await self.broker.open_position(signal)
            except Exception as exc:
                logger.exception(f"Broker open_position failed for {signal.contract}: {exc}")
                await self.repository.log_event(
                    "ERROR", "open_exception", f"{signal.contract}", {"error": str(exc)}
                )
                return {"status": "error", "error": str(exc)}

            if telegram and result.get("status") == "filled":
                await telegram.send_entry_filled(signal, result)

            # Save to DB
            signal_id = await self.repository.save_signal(signal.to_dict())
            await self.repository.save_order({
                "signal_id": signal_id,
                "contract": signal.contract,
                "side": signal.direction.value,
                "size": signal.size,
                "price": signal.entry_price,
                "order_type": "market",
                "external_id": result.get("order_id", ""),
                "status": result.get("status", "pending"),
            })

            if result.get("status") == "filled" and result.get("position"):
                pos = result["position"]
                pos["mode"] = "live" if self.settings.live_trading else "paper"
                db_pos_id = await self.repository.open_position(pos)
                pos["db_id"] = db_pos_id
                await self.repository.save_fill({
                    "order_id": result.get("order_id", ""),
                    "contract": signal.contract,
                    "side": signal.direction.value,
                    "size": signal.size,
                    "price": result.get("fill_price", signal.entry_price),
                    "fee": result.get("fee", 0.0),
                    "fee_asset": "USDT",
                })
                self.risk.add_position(PositionSnapshot(
                    symbol=pos["contract"],
                    direction=pos["direction"],
                    size=pos["size"],
                    entry_price=pos["entry_price"],
                    current_price=pos["entry_price"],
                    margin=pos["margin"],
                    leverage=pos["leverage"],
                ))

            return result

    async def check_exits(self, prices: dict[str, float], telegram=None) -> list[dict[str, Any]]:
        closed: list[dict[str, Any]] = []
        async with self._lock:
            for pos in list(self.positions):
                if pos.get("status") != "open":
                    continue
                symbol = pos["contract"]
                if symbol in getattr(self.broker, "suspended_symbols", set()):
                    continue
                price = prices.get(symbol, pos.get("entry_price", 0))
                direction = pos.get("direction", "LONG")
                entry = pos.get("entry_price", 0)
                stop = pos.get("stop_price", 0)
                tp1 = pos.get("tp1", 0)
                tp2 = pos.get("tp2", 0)
                tp3 = pos.get("tp3", 0)
                reason = None
                is_long = direction.upper() == "LONG"

                # Intratrade excursion tracking (net estimate: gross minus
                # entry fee paid and estimated exit taker fee). Feeds the
                # MFE/MAE columns so exit rules can be validated on real data.
                contract = self.contracts.get(symbol)
                multiplier = contract.quanto_multiplier if contract else 1.0
                size = pos.get("size", 0)
                exit_fee_est = abs(size * price * multiplier) * 0.0005
                net_estimate = pos.get("unrealized_pnl", 0.0) - pos.get("fees", 0.0) - exit_fee_est
                mfe = pos.get("mfe_pnl")
                mae = pos.get("mae_pnl")
                pos["mfe_pnl"] = net_estimate if mfe is None else max(mfe, net_estimate)
                pos["mae_pnl"] = net_estimate if mae is None else min(mae, net_estimate)
                if tp1 and ((is_long and price >= tp1) or (not is_long and price <= tp1)):
                    pos["tp1_hit"] = True
                if tp2 and ((is_long and price >= tp2) or (not is_long and price <= tp2)):
                    pos["tp2_hit"] = True
                if tp3 and ((is_long and price >= tp3) or (not is_long and price <= tp3)):
                    pos["tp3_hit"] = True

                # Trailing stop: activates once price reaches tp3.
                # The trailed stop starts at tp2 and follows the best
                # price by (tp3 - tp2) distance, ratcheting up only.
                if tp3 > 0 and tp2 > 0:
                    if direction.upper() == "LONG":
                        if price >= tp3:
                            pos["trailing_active"] = True
                        if pos.get("trailing_active"):
                            peak = max(price, pos.get("peak_price", price))
                            pos["peak_price"] = peak
                            new_stop = max(stop, tp2, peak - (tp3 - tp2))
                            if new_stop > stop:
                                pos["stop_price"] = new_stop
                                stop = new_stop
                    else:
                        if price <= tp3:
                            pos["trailing_active"] = True
                        if pos.get("trailing_active"):
                            trough = min(price, pos.get("peak_price", price))
                            pos["peak_price"] = trough
                            new_stop = min(stop, tp2, trough + (tp2 - tp3))
                            if new_stop < stop:
                                pos["stop_price"] = new_stop
                                stop = new_stop

                # Individual stop (original stop or trailed stop)
                if direction.upper() == "LONG":
                    if price <= stop:
                        reason = "trailing_stop" if stop > entry else "stop_loss"
                else:
                    if price >= stop:
                        reason = "trailing_stop" if stop < entry else "stop_loss"

                # Max duration
                opened = pos.get("opened_at")
                if opened:
                    try:
                        dt = datetime.fromisoformat(opened)
                        elapsed_min = (datetime.now(timezone.utc) - dt).total_seconds() / 60
                        if elapsed_min > self.settings.max_position_duration_minutes:
                            reason = "max_duration"
                    except Exception:
                        pass

                # Hard USD loss cap per position (no averaging down rule)
                if reason is None and pos.get("unrealized_pnl", 0.0) <= -self.settings.max_position_loss_usd:
                    reason = "max_position_loss"

                if reason:
                    try:
                        close_result = await self.broker.close_position(pos, reason, price)
                    except Exception as exc:
                        logger.exception(f"Broker close_position failed for {symbol}: {exc}")
                        await self.repository.log_event(
                            "ERROR", "close_exception", symbol,
                            {"error": str(exc), "reason": reason, "price": price},
                        )
                        if telegram:
                            await telegram.send_error(
                                "CLOSE FAILED — POSIÇÃO SEM PROTEÇÃO",
                                f"{symbol} {direction} @ {entry}\nreason: {reason}\nerror: {exc}",
                            )
                        continue
                    pos.update(close_result)
                    pos["status"] = "closed"
                    self.risk.remove_position(symbol)
                    pos["exit_price"] = close_result.get("exit_price", price)
                    await self.repository.close_position(pos.get("db_id") or pos.get("id"), {
                        "exit_price": close_result.get("exit_price", price),
                        "gross_pnl": close_result.get("gross_pnl", 0),
                        "fees": close_result.get("fees", 0),
                        "funding": close_result.get("funding", 0),
                        "net_pnl": close_result.get("net_pnl", 0),
                        "reason": reason,
                        "mfe_pnl": pos.get("mfe_pnl"),
                        "mae_pnl": pos.get("mae_pnl"),
                        "tp1_hit": pos.get("tp1_hit"),
                        "tp2_hit": pos.get("tp2_hit"),
                        "tp3_hit": pos.get("tp3_hit"),
                    })
                    closed.append({**close_result, "position": pos})

        return closed

    async def flush_excursions(self):
        """Persist in-memory MFE/MAE tracking for open positions."""
        async with self._lock:
            for pos in self.positions:
                if pos.get("status") == "open" and pos.get("db_id"):
                    await self.repository.update_position_excursion(pos["db_id"], pos)

    def net_pnl(self) -> float:
        return self.risk.net_pnl()
