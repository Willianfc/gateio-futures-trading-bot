import logging
from typing import Any

import numpy as np

from config import Settings
from features.btc_regime import BTCRegimeTracker

logger = logging.getLogger(__name__)


class LongShortScorer:
    def __init__(self, settings: Settings, regime_tracker: BTCRegimeTracker):
        self.settings = settings
        self.regime = regime_tracker

    def score_symbol(self, symbol: str, data: dict[str, Any]) -> tuple[float, float]:
        """Return (long_score, short_score) in 0-100 range."""
        long = self._long_score(data)
        short = self._short_score(data)

        # Anti-FOMO penalties apply to both
        penalty = self._anti_fomo_penalty(data)
        long = max(0.0, min(100.0, long - penalty))
        short = max(0.0, min(100.0, short - penalty))

        # Liquidity / volatility gate
        if not data.get("liquidity_passed") or not data.get("volatility_acceptable"):
            long = 0.0
            short = 0.0

        return round(long, 2), round(short, 2)

    def _long_score(self, data: dict[str, Any]) -> float:
        if not self.regime.allows_long():
            return 0.0

        trend = self._trend_score_long(data)
        momentum = self._momentum_score_long(data)
        volume = self._volume_score(data)
        flow = self._trade_flow_score_long(data)
        oi = self._oi_score_long(data)
        ob = self._order_book_score_long(data)
        deriv = self._derivatives_score_long(data)
        btc = self._btc_regime_score_long()
        liq = self._liquidity_score(data)
        vol = self._volatility_quality_score(data)

        return (
            trend * 15
            + momentum * 15
            + volume * 15
            + flow * 15
            + oi * 10
            + ob * 10
            + deriv * 5
            + btc * 5
            + liq * 5
            + vol * 5
        )

    def _short_score(self, data: dict[str, Any]) -> float:
        if not self.regime.allows_short():
            return 0.0

        trend = self._trend_score_short(data)
        momentum = self._momentum_score_short(data)
        volume = self._volume_score(data)
        flow = self._trade_flow_score_short(data)
        oi = self._oi_score_short(data)
        ob = self._order_book_score_short(data)
        deriv = self._derivatives_score_short(data)
        btc = self._btc_regime_score_short()
        liq = self._liquidity_score(data)
        vol = self._volatility_quality_score(data)

        return (
            trend * 15
            + momentum * 15
            + volume * 15
            + flow * 15
            + oi * 10
            + ob * 10
            + deriv * 5
            + btc * 5
            + liq * 5
            + vol * 5
        )

    # --- sub-scores (0-1) ---

    def _trend_score_long(self, d: dict[str, Any]) -> float:
        s = 0.0
        if d.get("ema9", 0) > d.get("ema21", 0):
            s += 0.4
        if d.get("ema21", 0) > d.get("ema50", 0):
            s += 0.4
        if d.get("close", 0) > d.get("vwap", 0):
            s += 0.2
        return min(1.0, s)

    def _trend_score_short(self, d: dict[str, Any]) -> float:
        s = 0.0
        if d.get("ema9", 0) < d.get("ema21", 0):
            s += 0.4
        if d.get("ema21", 0) < d.get("ema50", 0):
            s += 0.4
        if d.get("close", 0) < d.get("vwap", 0):
            s += 0.2
        return min(1.0, s)

    def _momentum_score_long(self, d: dict[str, Any]) -> float:
        s = 0.0
        rsi14 = d.get("rsi14", 50)
        if 45 <= rsi14 <= 70:
            s += 0.4
        if d.get("macd_histogram", 0) > 0:
            s += 0.3
        if d.get("return_5m", 0) > 0:
            s += 0.2
        if d.get("adx", 0) > 20:
            s += 0.1
        return min(1.0, s)

    def _momentum_score_short(self, d: dict[str, Any]) -> float:
        s = 0.0
        rsi14 = d.get("rsi14", 50)
        if 30 <= rsi14 <= 55:
            s += 0.4
        if d.get("macd_histogram", 0) < 0:
            s += 0.3
        if d.get("return_5m", 0) < 0:
            s += 0.2
        if d.get("adx", 0) > 20:
            s += 0.1
        return min(1.0, s)

    def _volume_score(self, d: dict[str, Any]) -> float:
        vr5 = d.get("volume_ratio_5m", 1.0)
        vr15 = d.get("volume_ratio_15m", 1.0)
        accel = d.get("volume_acceleration", 0.0)
        if vr5 < 1.0:
            return 0.0
        s = min(0.5, (vr5 - 1) * 0.25)
        s += min(0.3, max(0, accel) * 0.3)
        if vr15 > 1.2:
            s += 0.2
        return min(1.0, s)

    def _trade_flow_score_long(self, d: dict[str, Any]) -> float:
        bsr = d.get("buy_sell_ratio", 0.5)
        cvd_slope = d.get("cvd_slope", 0)
        s = 0.0
        if bsr > 0.55:
            s += 0.5 + min(0.3, (bsr - 0.55) * 1.5)
        if cvd_slope > 0:
            s += 0.2
        return min(1.0, s)

    def _trade_flow_score_short(self, d: dict[str, Any]) -> float:
        bsr = d.get("buy_sell_ratio", 0.5)
        cvd_slope = d.get("cvd_slope", 0)
        s = 0.0
        if bsr < 0.45:
            s += 0.5 + min(0.3, (0.45 - bsr) * 1.5)
        if cvd_slope < 0:
            s += 0.2
        return min(1.0, s)

    def _oi_score_long(self, d: dict[str, Any]) -> float:
        oi_delta = d.get("oi_delta_5m", 0)
        price_ret = d.get("return_5m", 0)
        if price_ret > 0 and oi_delta > 0:
            return 0.8
        if price_ret > 0 and oi_delta < 0:
            return 0.3
        return 0.0

    def _oi_score_short(self, d: dict[str, Any]) -> float:
        oi_delta = d.get("oi_delta_5m", 0)
        price_ret = d.get("return_5m", 0)
        if price_ret < 0 and oi_delta > 0:
            return 0.8
        if price_ret < 0 and oi_delta < 0:
            return 0.3
        return 0.0

    def _order_book_score_long(self, d: dict[str, Any]) -> float:
        obi = d.get("obi", 0.5)
        spread_pct = d.get("spread_pct", 1.0)
        if spread_pct > self.settings.max_spread_pct:
            return 0.0
        if obi > 0.55:
            return min(1.0, 0.5 + (obi - 0.55) * 3)
        return 0.0

    def _order_book_score_short(self, d: dict[str, Any]) -> float:
        obi = d.get("obi", 0.5)
        spread_pct = d.get("spread_pct", 1.0)
        if spread_pct > self.settings.max_spread_pct:
            return 0.0
        if obi < 0.45:
            return min(1.0, 0.5 + (0.45 - obi) * 3)
        return 0.0

    def _derivatives_score_long(self, d: dict[str, Any]) -> float:
        funding = d.get("funding_rate", 0)
        # Mildly positive funding is okay; very high positive is bad
        if funding > 0.001:
            return 0.0
        if funding < -0.0005:
            return 0.8  # funding pays shorts => longs get paid
        return 0.5

    def _derivatives_score_short(self, d: dict[str, Any]) -> float:
        funding = d.get("funding_rate", 0)
        if funding < -0.001:
            return 0.0
        if funding > 0.0005:
            return 0.8
        return 0.5

    def _btc_regime_score_long(self) -> float:
        return 1.0 if self.regime.regime not in ("BREAKDOWN", "BEARISH") else 0.0

    def _btc_regime_score_short(self) -> float:
        return 1.0 if self.regime.regime not in ("BREAKOUT", "BULLISH") else 0.0

    def _liquidity_score(self, d: dict[str, Any]) -> float:
        return 1.0 if d.get("liquidity_passed") else 0.0

    def _volatility_quality_score(self, d: dict[str, Any]) -> float:
        return d.get("volatility_quality", 0.0)

    def _anti_fomo_penalty(self, d: dict[str, Any]) -> float:
        penalty = 0.0
        rsi = d.get("rsi14", 50)
        if rsi > 80 or rsi < 20:
            penalty += 15
        dist_ema21 = abs(d.get("dist_ema21_pct", 0))
        if dist_ema21 > 3.0:
            penalty += 10
        funding = abs(d.get("funding_rate", 0))
        if funding > 0.001:
            penalty += 10
        volume_zscore = d.get("volume_zscore", 0)
        if volume_zscore > 5:
            penalty += 10
        range_5m = abs(d.get("range_5m", 0))
        if range_5m > 5:
            penalty += 15
        return penalty
