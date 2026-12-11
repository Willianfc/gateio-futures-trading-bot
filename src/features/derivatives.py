import asyncio
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class OISeries:
    history: deque[tuple[float, float]] = field(default_factory=lambda: deque(maxlen=500))

    def add(self, ts: float, oi: float):
        self.history.append((ts, oi))

    def delta(self, seconds: float) -> float:
        now = self.history[-1][0] if self.history else 0
        target_ts = now - seconds
        # Find closest sample at or before target_ts
        for ts, oi in reversed(self.history):
            if ts <= target_ts:
                return self.history[-1][1] - oi
        if len(self.history) >= 2:
            return self.history[-1][1] - self.history[0][1]
        return 0.0

    def delta_pct(self, seconds: float) -> float:
        now_oi = self.history[-1][1] if self.history else 0
        delta = self.delta(seconds)
        if now_oi and now_oi != 0:
            return delta / now_oi * 100
        return 0.0


class DerivativesStore:
    def __init__(self):
        self.oi_series: dict[str, OISeries] = {}
        self.last_stats: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def update(self, symbol: str, stats: dict[str, Any], ts: float):
        async with self._lock:
            if symbol not in self.oi_series:
                self.oi_series[symbol] = OISeries()
            self.oi_series[symbol].add(ts, float(stats.get("open_interest", 0) or 0))
            self.last_stats[symbol] = stats

    async def features(self, symbol: str, price_change_pct: float) -> dict[str, Any]:
        async with self._lock:
            series = self.oi_series.get(symbol)
            stats = self.last_stats.get(symbol, {})
            oi_delta_1m = series.delta(60) if series else 0.0
            oi_delta_5m = series.delta(300) if series else 0.0
            oi_delta_15m = series.delta(900) if series else 0.0
            oi_delta_1h = series.delta(3600) if series else 0.0

            funding = float(stats.get("funding_rate", 0) or 0)
            funding_extreme = abs(funding) > 0.001

            long_liq = float(stats.get("long_liq_amount", 0) or 0)
            short_liq = float(stats.get("short_liq_amount", 0) or 0)
            total_liq = long_liq + short_liq
            liq_imbalance = 0.0
            if total_liq > 0:
                liq_imbalance = (long_liq - short_liq) / total_liq

            return {
                "oi": float(stats.get("open_interest", 0) or 0),
                "oi_delta_1m": oi_delta_1m,
                "oi_delta_5m": oi_delta_5m,
                "oi_delta_15m": oi_delta_15m,
                "oi_delta_1h": oi_delta_1h,
                "funding_rate": funding,
                "funding_extreme": funding_extreme,
                "long_liq": long_liq,
                "short_liq": short_liq,
                "liquidation_imbalance": liq_imbalance,
                "lsr_taker": float(stats.get("lsr_taker", 0.5) or 0.5),
                "lsr_account": float(stats.get("lsr_account", 0.5) or 0.5),
                "oi_price_direction": self._interpret_oi_direction(price_change_pct, oi_delta_5m),
            }

    def _interpret_oi_direction(self, price_change_pct: float, oi_delta: float) -> str:
        if abs(price_change_pct) < 0.02:
            return "neutral"
        if price_change_pct > 0:
            return "new_longs" if oi_delta > 0 else "short_covering"
        return "new_shorts" if oi_delta > 0 else "long_liquidation"
