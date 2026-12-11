import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from config import Settings
from exchange.contracts import PerpContract
from exchange.gate_rest import GateRestClient
from strategy.signal import Direction, Signal

logger = logging.getLogger(__name__)


class GateLiveBroker:
    """Live broker: sends real orders to Gate.io and tracks positions
    with the same shape as PaperBroker so the manager works unchanged."""

    def __init__(self, settings: Settings, client: GateRestClient, contracts: dict[str, PerpContract]):
        self.settings = settings
        self.client = client
        self.contracts = contracts
        self.positions: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.fees_total = 0.0
        self._order_seq = 0
        self._snapshot: dict[str, Any] | None = None
        self._snapshot_time = 0.0
        self._snapshot_lock = asyncio.Lock()
        self.suspended_symbols: set[str] = set()
        self.reconciliation_blocked = False

    async def open_position(self, signal: Signal) -> dict[str, Any]:
        if signal.contract == "BTC_USDT":
            raise ValueError("BTC_USDT is reference-only and cannot be traded by this bot")
        if self.reconciliation_blocked:
            raise RuntimeError("Live orders suspended until exchange reconciliation is resolved and bot restarted")
        contract = self.contracts.get(signal.contract)
        if not contract:
            raise ValueError(f"Unknown contract {signal.contract}")

        try:
            await self.client.set_leverage(signal.contract, signal.leverage)
        except Exception as exc:
            logger.warning(f"Could not set leverage for {signal.contract}: {exc}")

        order_payload = {
            "contract": signal.contract,
            "size": signal.size if signal.direction == Direction.LONG else -signal.size,
            "price": "0",  # market order
            "tif": "ioc",
            "reduce_only": False,
        }
        result = await self.client.create_order(order_payload)
        self._order_seq += 1
        order_id = str(result.get("id") or f"live_{self._order_seq}")

        fill_price = float(result.get("fill_price") or signal.entry_price)
        multiplier = contract.quanto_multiplier or 1.0
        notional = abs(signal.size * fill_price * multiplier)
        fee = notional * 0.0005  # taker 0.05%

        position = {
            "id": f"pos_{order_id}",
            "order_id": order_id,
            "contract": signal.contract,
            "direction": signal.direction.value,
            "side": "buy" if signal.direction == Direction.LONG else "sell",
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
        self.orders.append({"id": order_id, "contract": signal.contract, "size": signal.size,
                            "status": "filled", "created_at": position["opened_at"]})
        self.fills.append({"order_id": order_id, "contract": signal.contract,
                           "size": signal.size, "price": fill_price, "fee": fee})
        self.fees_total += fee

        return {
            "status": "filled",
            "order_id": order_id,
            "position": position,
            "fill_price": fill_price,
            "fee": fee,
            "external_id": order_id,
            "order_response": result,
        }

    async def close_position(self, position: dict[str, Any], reason: str,
                             current_price: float | None = None) -> dict[str, Any]:
        if position.get("contract") == "BTC_USDT":
            raise ValueError("BTC_USDT is external and cannot be closed by this bot")
        if position.get("status") != "open":
            return {"status": "already_closed"}

        symbol = position["contract"]
        direction = position["direction"]
        size = position["size"]
        close_size = -size if direction.upper() == "LONG" else size

        order_payload = {
            "contract": symbol,
            "size": int(close_size),
            "price": "0",
            "tif": "ioc",
            "reduce_only": True,
        }
        result = await self.client.create_order(order_payload)
        close_order_id = str(result.get("id") or "")

        contract = self.contracts.get(symbol)
        multiplier = contract.quanto_multiplier if contract else 1.0
        exit_price = float(result.get("fill_price") or current_price or position["entry_price"])
        entry_price = position["entry_price"]

        if direction.upper() == "LONG":
            gross_pnl = (exit_price - entry_price) * size * multiplier
        else:
            gross_pnl = (entry_price - exit_price) * size * multiplier

        entry_fee = position.get("fees", 0.0)
        exit_fee = abs(size * exit_price * multiplier) * 0.0005
        fee_source = "estimated"
        try:
            trades = await self.client.get_my_trades(symbol, limit=100)
            entry_real = sum(
                abs(float(t.get("fee") or 0))
                for t in trades if str(t.get("order_id")) == str(position.get("order_id"))
            )
            exit_real = sum(
                abs(float(t.get("fee") or 0))
                for t in trades if str(t.get("order_id")) == close_order_id
            )
            if entry_real > 0:
                entry_fee = entry_real
            if exit_real > 0:
                exit_fee = exit_real
            if entry_real > 0 or exit_real > 0:
                fee_source = "gate_my_trades"
        except Exception as exc:
            logger.warning(f"Real fee lookup failed for {symbol}: {exc}")
        position["fee_source"] = fee_source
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
            "order_response": result,
        }

    async def update_prices(self, prices: dict[str, float]):
        for pos in self.positions:
            if pos["status"] != "open":
                continue
            price = prices.get(pos["contract"], pos["entry_price"])
            entry = pos["entry_price"]
            size = pos["size"]
            contract = self.contracts.get(pos["contract"])
            multiplier = contract.quanto_multiplier if contract else 1.0
            if pos["direction"].upper() == "LONG":
                pos["unrealized_pnl"] = (price - entry) * size * multiplier
            else:
                pos["unrealized_pnl"] = (entry - price) * size * multiplier
            pos["current_price"] = price

    async def get_open_positions(self) -> list[dict[str, Any]]:
        return [p for p in self.positions if p["status"] == "open" and p["contract"] != "BTC_USDT"]

    async def recover_positions(self, saved: list[dict[str, Any]] | None = None) -> None:
        """Re-adopt remote positions only when they exactly match a local open
        record (contract + side + size). Unknown or mismatched remote
        positions are left for reconciliation to flag — never managed."""
        snapshot = await self.exchange_snapshot(force=True)
        saved_by_symbol = {
            p["contract"]: p
            for p in (saved or [])
            if p.get("status") == "open" and not p.get("excluded")
            and p["contract"] != "BTC_USDT"
        }
        for rp in snapshot["positions"]:
            symbol = rp["contract"]
            if symbol == "BTC_USDT":
                continue
            saved_pos = saved_by_symbol.get(symbol)
            if not saved_pos:
                continue
            remote_size = int(float(rp.get("size", 0) or 0))
            local_size = int(saved_pos["size"]) * (
                1 if str(saved_pos["direction"]).upper() == "LONG" else -1
            )
            if remote_size != local_size:
                continue
            opened_at = saved_pos.get("opened_at")
            try:
                opened_iso = datetime.fromtimestamp(float(opened_at), timezone.utc).isoformat()
            except (TypeError, ValueError, OSError):
                opened_iso = datetime.now(timezone.utc).isoformat()
            self.positions.append({
                "id": f"recovered_{saved_pos['id']}",
                "db_id": saved_pos["id"],
                "order_id": "",
                "contract": symbol,
                "direction": saved_pos["direction"],
                "entry_price": saved_pos["entry_price"],
                "size": saved_pos["size"],
                "margin": saved_pos["margin"],
                "leverage": saved_pos["leverage"],
                "stop_price": saved_pos["stop_price"],
                "tp1": saved_pos["tp1"],
                "tp2": saved_pos["tp2"],
                "tp3": saved_pos["tp3"],
                "status": "open",
                "opened_at": opened_iso,
                "unrealized_pnl": 0.0,
                "realized_pnl": 0.0,
                "fees": saved_pos.get("fees") or 0.0,
                "funding": saved_pos.get("funding") or 0.0,
                "mfe_pnl": saved_pos.get("mfe_pnl"),
                "mae_pnl": saved_pos.get("mae_pnl"),
                "tp1_hit": bool(saved_pos.get("tp1_hit")),
                "tp2_hit": bool(saved_pos.get("tp2_hit")),
                "tp3_hit": bool(saved_pos.get("tp3_hit")),
            })
            logger.info(f"Recovered {symbol} position from local record {saved_pos['id']}")

    async def exchange_snapshot(self, force: bool = False) -> dict[str, Any]:
        async with self._snapshot_lock:
            now = asyncio.get_running_loop().time()
            if not force and self._snapshot is not None and now - self._snapshot_time < 3:
                return self._snapshot
            positions = await self.client.get_positions()
            account = await self.client.get_account()
            self._snapshot = {
                "positions": [p for p in positions if int(float(p.get("size", 0) or 0)) != 0],
                "account": account,
            }
            self._snapshot_time = asyncio.get_running_loop().time()
            return self._snapshot

    def reconciliation_issues(self, snapshot: dict[str, Any], saved: list[dict[str, Any]]) -> list[str]:
        remote = {p["contract"]: int(float(p["size"])) for p in snapshot["positions"]
                  if p["contract"] != "BTC_USDT"}
        local = {
            p["contract"]: int(p["size"]) * (1 if p["direction"].upper() == "LONG" else -1)
            for p in self.positions if p["status"] == "open" and p["contract"] != "BTC_USDT"
        }
        stale_saved = {p["contract"] for p in saved if p.get("status") == "open" and not p.get("excluded")
                       and p["contract"] != "BTC_USDT" and p["contract"] not in remote}
        return sorted(stale_saved | {symbol for symbol in remote.keys() | local.keys()
                                     if remote.get(symbol) != local.get(symbol)})

    async def get_balance(self) -> float:
        account = await self.client.get_account()
        if isinstance(account, dict):
            try:
                return float(account.get("available", 0) or 0)
            except (TypeError, ValueError):
                return 0.0
        return 0.0
