import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class Trade:
    id: int
    timestamp: float
    price: float
    size: float
    side: str  # buy or sell
    amount: float = 0.0


@dataclass
class TradeFlow:
    trades: deque[Trade] = field(default_factory=lambda: deque(maxlen=2000))
    # Rolling CVD samples: (timestamp, cvd) per batch for slope calculation
    cvd_history: deque[tuple[float, float]] = field(default_factory=lambda: deque(maxlen=600))
    taker_buy_volume: float = 0.0
    taker_sell_volume: float = 0.0
    cvd: float = 0.0
    buy_sell_ratio: float = 0.5
    trade_count: int = 0
    avg_trade_size: float = 0.0
    large_trade_ratio: float = 0.0
    last_update: float = 0.0

    def ingest(self, trade: Trade):
        self.trades.append(trade)
        amount = abs(trade.amount) or abs(trade.price * trade.size)
        if trade.side == "buy":
            self.taker_buy_volume += amount
            self.cvd += amount
        else:
            self.taker_sell_volume += amount
            self.cvd -= amount
        self.last_update = trade.timestamp

    def ingest_ws_batch(self, payload: list[dict[str, Any]]):
        # Gate.io futures trades: NO "side" field — sign of `size` is the taker
        # direction (positive = buy, negative = sell). Timestamps come as
        # create_time (sec) or create_time_ms (ms).
        for t in payload:
            raw_size = float(t.get("size", 0) or 0)
            side = "buy" if raw_size > 0 else "sell"
            size = abs(raw_size)
            price = float(t.get("price", 0) or 0)
            amount = float(t.get("amount", 0) or price * size)
            ts = float(t.get("create_time", 0) or t.get("time", 0) or 0)
            if ts > 1e12:
                ts /= 1000.0
            self.ingest(
                Trade(
                    id=int(t.get("id", 0)),
                    timestamp=ts,
                    price=price,
                    size=size,
                    side=side,
                    amount=amount,
                )
            )
        if payload:
            ts = float(payload[-1].get("create_time", 0) or 0)
            self.cvd_history.append((ts, self.cvd))
        self._recalc()

    def _recalc(self):
        # BSR over the rolling trade window (deque maxlen) — more responsive
        # than all-time accumulation
        buy_vol = sell_vol = 0.0
        for tr in self.trades:
            amt = abs(tr.amount) or abs(tr.price * tr.size)
            if tr.side == "buy":
                buy_vol += amt
            else:
                sell_vol += amt
        total_vol = buy_vol + sell_vol
        if total_vol > 0:
            self.buy_sell_ratio = buy_vol / total_vol
        self.trade_count = len(self.trades)
        sizes = [abs(t.size) for t in self.trades]
        if sizes:
            self.avg_trade_size = sum(sizes) / len(sizes)
            avg = self.avg_trade_size
            large = [s for s in sizes if s >= avg * 2]
            self.large_trade_ratio = len(large) / len(sizes) if sizes else 0.0

    def stats(self) -> dict[str, float]:
        return {
            "taker_buy_volume": self.taker_buy_volume,
            "taker_sell_volume": self.taker_sell_volume,
            "cvd": self.cvd,
            "buy_sell_ratio": self.buy_sell_ratio,
            "trade_count": self.trade_count,
            "avg_trade_size": self.avg_trade_size,
            "large_trade_ratio": self.large_trade_ratio,
        }

    def cvd_slope(self, lookback: int = 20) -> float:
        # Signed USD change of CVD over the last `lookback` batch samples
        if len(self.cvd_history) < 3:
            return 0.0
        past_idx = max(0, len(self.cvd_history) - 1 - lookback)
        return self.cvd_history[-1][1] - self.cvd_history[past_idx][1]
