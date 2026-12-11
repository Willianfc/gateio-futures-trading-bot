import logging
from dataclasses import dataclass, field

from config import Settings

logger = logging.getLogger(__name__)


@dataclass
class PositionSnapshot:
    symbol: str
    direction: str
    size: int
    entry_price: float
    current_price: float
    margin: float
    leverage: int
    unrealized_pnl: float = 0.0
    fees: float = 0.0
    funding: float = 0.0


@dataclass
class PortfolioRisk:
    positions: list[PositionSnapshot] = field(default_factory=list)
    fees_total: float = 0.0
    funding_total: float = 0.0
    settings: Settings = field(default=None)  # type: ignore

    def __post_init__(self):
        if self.settings is None:
            from config import Settings

            self.settings = Settings()

    def add_position(self, pos: PositionSnapshot):
        self.positions.append(pos)

    def remove_position(self, symbol: str):
        self.positions = [p for p in self.positions if p.symbol != symbol]

    def update_price(self, symbol: str, price: float):
        for pos in self.positions:
            if pos.symbol == symbol:
                if pos.direction.upper() == "LONG":
                    pos.unrealized_pnl = (price - pos.entry_price) * pos.size * pos.margin / (
                        pos.entry_price * pos.leverage
                    ) if pos.entry_price else 0
                else:
                    pos.unrealized_pnl = (pos.entry_price - price) * pos.size * pos.margin / (
                        pos.entry_price * pos.leverage
                    ) if pos.entry_price else 0
                pos.current_price = price

    def net_pnl(self) -> float:
        gross = sum(p.unrealized_pnl for p in self.positions)
        return gross - self.fees_total - self.funding_total

    def check_global_stop(self) -> bool:
        return self.net_pnl() <= -self.settings.max_portfolio_loss_usd

    def check_portfolio_tp(self) -> bool:
        return self.net_pnl() >= self.settings.portfolio_take_profit_usd

    def individual_stop_hit(self, pos: PositionSnapshot) -> bool:
        return pos.unrealized_pnl <= -self.settings.max_position_loss_usd

    def to_dict(self) -> dict:
        return {
            "positions": [
                {
                    "symbol": p.symbol,
                    "direction": p.direction,
                    "size": p.size,
                    "entry_price": p.entry_price,
                    "current_price": p.current_price,
                    "margin": p.margin,
                    "leverage": p.leverage,
                    "unrealized_pnl": round(p.unrealized_pnl, 6),
                    "fees": p.fees,
                    "funding": p.funding,
                }
                for p in self.positions
            ],
            "fees_total": self.fees_total,
            "funding_total": self.funding_total,
            "net_pnl": round(self.net_pnl(), 6),
            "global_stop": self.check_global_stop(),
            "portfolio_tp": self.check_portfolio_tp(),
        }
