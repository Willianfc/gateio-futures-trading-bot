import logging
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class PriceLevel:
    price: float
    size: float


@dataclass
class OrderBook:
    symbol: str
    bids: dict[float, float] = field(default_factory=dict)
    asks: dict[float, float] = field(default_factory=dict)
    last_update_id: int = 0
    last_u: int = 0
    last_update_time: float = 0.0
    synced: bool = False

    def snapshot(self, data: dict[str, Any]) -> bool:
        """Load snapshot from REST. Returns True if successful."""
        self.bids.clear()
        self.asks.clear()
        try:
            for b in data.get("bids", []):
                p, s = float(b["p"]), float(b["s"])
                if s > 0:
                    self.bids[p] = s
            for a in data.get("asks", []):
                p, s = float(a["p"]), float(a["s"])
                if s > 0:
                    self.asks[p] = s
            self.last_update_id = int(data.get("id", 0))
            self.last_u = self.last_update_id
            self.synced = True
            self.last_update_time = time.monotonic()
            return True
        except (KeyError, ValueError) as exc:
            logger.warning(f"OrderBook snapshot parse error for {self.symbol}: {exc}")
            self.synced = False
            return False

    def apply_update(self, update: dict[str, Any]) -> bool:
        """Apply WS order book update. Returns False if gap detected."""
        try:
            U = int(update["U"])
            u = int(update["u"])
        except (KeyError, ValueError):
            return True  # unknown format, ignore

        if u <= self.last_u:
            return True  # already processed

        if not self.synced:
            return False  # need snapshot first

        # Expect overlap or continuation
        if U > self.last_u + 1:
            logger.warning(f"OrderBook gap on {self.symbol}: {U} > {self.last_u + 1}")
            self.synced = False
            return False

        for side, key in (("b", self.bids), ("a", self.asks)):
            for level in update.get(side, []):
                p = float(level["p"])
                s = float(level["s"])
                if s == 0:
                    key.pop(p, None)
                else:
                    key[p] = s

        self.last_u = u
        self.last_update_id = u
        self.last_update_time = time.monotonic()
        return True

    def best_bid(self) -> float:
        return max(self.bids.keys()) if self.bids else 0.0

    def best_ask(self) -> float:
        return min(self.asks.keys()) if self.asks else 0.0

    def mid_price(self) -> float:
        b, a = self.best_bid(), self.best_ask()
        if b > 0 and a > 0:
            return (b + a) / 2
        return 0.0

    def spread(self) -> float:
        b, a = self.best_bid(), self.best_ask()
        if b > 0 and a > 0:
            return a - b
        return 0.0

    def spread_pct(self) -> float:
        mid = self.mid_price()
        if mid > 0:
            return self.spread() / mid
        return 0.0

    def depth(self, side: str, pct: float, ref_price: float | None = None) -> float:
        price = ref_price or self.mid_price()
        if price <= 0:
            return 0.0
        band = price * pct
        levels = self.bids if side == "bid" else self.asks
        if side == "bid":
            return sum(s for p, s in levels.items() if price - p <= band)
        return sum(s for p, s in levels.items() if p - price <= band)

    def imbalance(self) -> float:
        bid_vol = sum(self.bids.values())
        ask_vol = sum(self.asks.values())
        total = bid_vol + ask_vol
        if total > 0:
            return bid_vol / total
        return 0.5

    def microprice(self) -> float:
        b, a = self.best_bid(), self.best_bid()
        if b > 0 and a > 0:
            bq = self.bids.get(b, 0)
            aq = self.asks.get(a, 0)
            total = bq + aq
            if total > 0:
                return (b * aq + a * bq) / total
        return self.mid_price()

    def is_stale(self, max_age_seconds: float = 30.0) -> bool:
        if not self.synced:
            return True
        return (time.monotonic() - self.last_update_time) > max_age_seconds
