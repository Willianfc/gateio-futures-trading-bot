import logging
from datetime import datetime, timezone
from typing import Any

from config import Settings
from storage.repository import Repository

logger = logging.getLogger(__name__)


class CycleManager:
    def __init__(self, settings: Settings, repository: Repository):
        self.settings = settings
        self.repository = repository
        self.active_cycle_id: int | None = None

    async def start(self) -> int:
        self.active_cycle_id = await self.repository.start_cycle()
        logger.info(f"Cycle started: {self.active_cycle_id}")
        return self.active_cycle_id

    async def end(self, positions: list[dict[str, Any]]) -> dict[str, Any]:
        p1 = positions[0] if len(positions) > 0 else {}
        p2 = positions[1] if len(positions) > 1 else {}

        fees_total = sum(p.get("fees", 0) for p in positions)
        funding_total = sum(p.get("funding", 0) for p in positions)
        net_pnl = sum(p.get("net_pnl", 0) for p in positions)

        data = {
            "position_1_contract": p1.get("contract", ""),
            "position_1_pnl": p1.get("net_pnl", 0),
            "position_2_contract": p2.get("contract", ""),
            "position_2_pnl": p2.get("net_pnl", 0),
            "fees_total": fees_total,
            "funding_total": funding_total,
            "net_pnl": net_pnl,
            "outcome": "profit" if net_pnl >= self.settings.portfolio_take_profit_usd else ("loss" if net_pnl <= -self.settings.max_portfolio_loss_usd else "closed"),
        }

        if self.active_cycle_id:
            await self.repository.end_cycle(self.active_cycle_id, data)
        self.active_cycle_id = None
        return data
