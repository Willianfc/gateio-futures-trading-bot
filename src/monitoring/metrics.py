import logging
from typing import Any

from storage.repository import Repository

logger = logging.getLogger(__name__)


class MetricsCollector:
    def __init__(self, repository: Repository, live: bool = False):
        self.repository = repository
        self.live = live

    async def calculate(self) -> dict[str, Any]:
        closed = await self.repository.get_closed_positions(limit=1000, live=self.live)
        wins = [p for p in closed if p.get("net_pnl", 0) > 0]
        losses = [p for p in closed if p.get("net_pnl", 0) <= 0]
        gross_profit = sum(p["net_pnl"] for p in wins)
        gross_loss = sum(p["net_pnl"] for p in losses)
        net_pnl = gross_profit + gross_loss
        fees = sum(p.get("fees", 0) for p in closed)
        funding = sum(p.get("funding", 0) for p in closed)

        win_rate = len(wins) / len(closed) * 100 if closed else 0.0
        avg_win = gross_profit / len(wins) if wins else 0.0
        avg_loss = gross_loss / len(losses) if losses else 0.0
        profit_factor = abs(gross_profit / gross_loss) if gross_loss != 0 else 999.0

        # Max drawdown from cumulative net_pnl
        cumulative = 0.0
        peak = 0.0
        max_dd = 0.0
        for p in sorted(closed, key=lambda x: x.get("closed_at", 0) or 0):
            cumulative += p.get("net_pnl", 0)
            peak = max(peak, cumulative)
            dd = peak - cumulative
            max_dd = max(max_dd, dd)

        pnl_long = sum(p.get("net_pnl", 0) for p in closed if p.get("direction", "").upper() == "LONG")
        pnl_short = sum(p.get("net_pnl", 0) for p in closed if p.get("direction", "").upper() == "SHORT")

        return {
            "trades_total": len(closed),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(win_rate, 2),
            "gross_profit": round(gross_profit, 4),
            "gross_loss": round(gross_loss, 4),
            "net_pnl": round(net_pnl, 4),
            "fees_total": round(fees, 4),
            "funding_total": round(funding, 4),
            "average_win": round(avg_win, 4),
            "average_loss": round(avg_loss, 4),
            "profit_factor": round(profit_factor, 2),
            "max_drawdown": round(max_dd, 4),
            "pnl_long": round(pnl_long, 4),
            "pnl_short": round(pnl_short, 4),
        }
