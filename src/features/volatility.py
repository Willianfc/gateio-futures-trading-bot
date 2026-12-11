from typing import Any

import pandas as pd


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def compute_volatility_features(df: pd.DataFrame, settings_min_atr_pct: float, settings_max_atr_pct: float) -> dict[str, Any]:
    close = df["close"]
    last = len(df) - 1
    atr_series = _atr(df)
    atr_val = float(atr_series.iloc[last]) if not pd.isna(atr_series.iloc[last]) else 0.0
    atr_pct = atr_val / close.iloc[last] * 100 if close.iloc[last] else 0.0

    rv_20 = close.pct_change().rolling(20, min_periods=5).std().iloc[last] * 100
    rv_60 = close.pct_change().rolling(60, min_periods=10).std().iloc[last] * 100

    range_5m = (close.iloc[-5:].max() - close.iloc[-5:].min()) / close.iloc[last] * 100 if close.iloc[last] else 0.0
    range_15m = (close.iloc[-15:].max() - close.iloc[-15:].min()) / close.iloc[last] * 100 if close.iloc[last] else 0.0
    range_1h = (close.iloc[-60:].max() - close.iloc[-60:].min()) / close.iloc[last] * 100 if close.iloc[last] else 0.0

    acceptable = settings_min_atr_pct <= atr_pct <= settings_max_atr_pct

    return {
        "atr_pct": atr_pct,
        "realized_vol_20": rv_20,
        "realized_vol_60": rv_60,
        "range_5m": range_5m,
        "range_15m": range_15m,
        "range_1h": range_1h,
        "volatility_acceptable": acceptable,
        "volatility_quality": _volatility_quality(atr_pct, settings_min_atr_pct, settings_max_atr_pct),
    }


def _volatility_quality(atr_pct: float, min_pct: float, max_pct: float) -> float:
    """Score 0-1 for volatility quality (higher = better balanced)."""
    if atr_pct < min_pct or atr_pct > max_pct:
        return 0.0
    mid = (min_pct + max_pct) / 2
    deviation = abs(atr_pct - mid) / (mid + 1e-9)
    return max(0.0, 1.0 - deviation)
