from typing import Any

import pandas as pd

from .technical import adx, compute_indicators, ema


def classify_btc_regime(df_1m: pd.DataFrame, df_1h: pd.DataFrame) -> str:
    """Classify BTC market regime based on 1m and 1h data."""
    try:
        close_1h = df_1h["close"]
        high_1h = df_1h["high"]
        low_1h = df_1h["low"]
        ema50 = ema(close_1h, 50).iloc[-1]
        last_close = close_1h.iloc[-1]
        adx_val = adx(high_1h, low_1h, close_1h, 14).iloc[-1]
        indicators = compute_indicators(df_1m)
        rsi = indicators.get("rsi14", 50)
        atr_pct = indicators.get("atr_pct", 0)
        vol_20 = df_1m["close"].pct_change().rolling(20).std().iloc[-1] * 100
        mean_vol = df_1m["close"].pct_change().rolling(120).std().mean() * 100

        # Detect breakout/breakdown first
        volume_1h = df_1h["volume"].iloc[-1]
        avg_vol_1h = df_1h["volume"].rolling(5).mean().iloc[-1]
        if last_close > ema50 and volume_1h > avg_vol_1h * 2:
            return "BREAKOUT"
        if last_close < ema50 and volume_1h > avg_vol_1h * 2:
            return "BREAKDOWN"

        if mean_vol and vol_20 > mean_vol * 2:
            return "HIGH_VOLATILITY"

        if adx_val > 25:
            if rsi > 50:
                return "BULLISH"
            return "BEARISH"

        return "NEUTRAL"
    except Exception:
        return "NEUTRAL"


class BTCRegimeTracker:
    def __init__(self):
        self.regime: str = "NEUTRAL"
        self.last_update: float = 0.0

    def update(self, indicators: dict[str, Any]):
        # Use regime passed from feature builder if available, else keep current
        if "regime" in indicators:
            self.regime = indicators["regime"]
            self.last_update = indicators.get("timestamp", self.last_update)

    def allows_long(self) -> bool:
        return self.regime != "BREAKDOWN"

    def allows_short(self) -> bool:
        return self.regime != "BREAKOUT"
