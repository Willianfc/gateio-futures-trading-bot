import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class Candle:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float = 0.0


class CandleStore:
    def __init__(self, max_size: int = 500):
        self.candles: deque[Candle] = deque(maxlen=max_size)
        self.last_update: float = 0.0

    def add(self, candle: Candle):
        # Replace existing if same timestamp, otherwise append
        for i, c in enumerate(self.candles):
            if c.timestamp == candle.timestamp:
                self.candles[i] = candle
                self.last_update = candle.timestamp
                return
        self.candles.append(candle)
        self.last_update = candle.timestamp

    def add_many(self, candles: list[Candle]):
        for c in candles:
            self.add(c)

    def list(self, n: int = 500) -> list[Candle]:
        return list(self.candles)[-n:]

    def closes(self, n: int = 500) -> np.ndarray:
        return np.array([c.close for c in self.list(n)], dtype=float)

    def highs(self, n: int = 500) -> np.ndarray:
        return np.array([c.high for c in self.list(n)], dtype=float)

    def lows(self, n: int = 500) -> np.ndarray:
        return np.array([c.low for c in self.list(n)], dtype=float)

    def volumes(self, n: int = 500) -> np.ndarray:
        return np.array([c.volume for c in self.list(n)], dtype=float)

    def is_ready(self, min_count: int = 50) -> bool:
        return len(self.candles) >= min_count


def parse_ws_candle(payload: Any) -> Candle:
    # Gate.io candlestick can be a dict {"t", "o", "h", "l", "c", "v"} or a list
    if isinstance(payload, dict):
        return Candle(
            timestamp=int(payload.get("t", 0)),
            open=float(payload.get("o", 0)),
            high=float(payload.get("h", 0)),
            low=float(payload.get("l", 0)),
            close=float(payload.get("c", 0)),
            volume=float(payload.get("v", 0)),
            quote_volume=float(payload.get("sum", 0)),
        )
    # List format
    return Candle(
        timestamp=int(payload[0]),
        open=float(payload[1]),
        high=float(payload[2]),
        low=float(payload[3]),
        close=float(payload[4]),
        volume=float(payload[5]) if len(payload) > 5 else 0.0,
        quote_volume=float(payload[6]) if len(payload) > 6 else 0.0,
    )
