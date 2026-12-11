from typing import Any

import numpy as np
import pandas as pd


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False, min_periods=length).mean()


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / length, min_periods=length).mean()
    avg_loss = loss.ewm(alpha=1 / length, min_periods=length).mean()
    rs = avg_gain / avg_loss
    rsi_series = 100 - (100 / (1 + rs))
    return rsi_series


def macd(
    series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series, pd.Series]:
    fast_ema = ema(series, fast)
    slow_ema = ema(series, slow)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line, signal)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def atr(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.ewm(span=length, adjust=False, min_periods=length).mean()


def bollinger(series: pd.Series, length: int = 20, std_dev: float = 2.0) -> tuple[pd.Series, pd.Series, pd.Series]:
    middle = series.rolling(window=length, min_periods=length).mean()
    std = series.rolling(window=length, min_periods=length).std()
    upper = middle + std_dev * std
    lower = middle - std_dev * std
    return upper, middle, lower


def adx(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 14) -> pd.Series:
    plus_dm = high.diff()
    minus_dm = -low.diff()
    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)
    tr1 = high - low
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low - close.shift(1)).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr_val = tr.ewm(span=length, adjust=False, min_periods=length).mean()
    plus_di = 100 * (plus_dm.ewm(span=length, adjust=False, min_periods=length).mean() / atr_val)
    minus_di = 100 * (minus_dm.ewm(span=length, adjust=False, min_periods=length).mean() / atr_val)
    dx = (abs(plus_di - minus_di) / (plus_di + minus_di)) * 100
    adx_series = dx.ewm(span=length, adjust=False, min_periods=length).mean()
    return adx_series


def vwap(high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series) -> pd.Series:
    typical_price = (high + low + close) / 3
    cumulative_tp_vol = (typical_price * volume).cumsum()
    cumulative_vol = volume.cumsum()
    return cumulative_tp_vol / cumulative_vol


def realized_volatility(returns: pd.Series, window: int = 20) -> pd.Series:
    return returns.rolling(window=window, min_periods=window).std() * np.sqrt(60 * 24)


def compute_indicators(df: pd.DataFrame) -> dict[str, Any]:
    """Expects columns: open, high, low, close, volume."""
    close = df["close"]
    high = df["high"]
    low = df["low"]
    volume = df["volume"]

    ema9 = ema(close, 9)
    ema21 = ema(close, 21)
    ema50 = ema(close, 50)
    ema200 = ema(close, 200)

    last = len(df) - 1
    out = {}

    out["ema9"] = ema9.iloc[last]
    out["ema21"] = ema21.iloc[last]
    out["ema50"] = ema50.iloc[last]
    out["ema200"] = ema200.iloc[last]

    out["rsi7"] = rsi(close, 7).iloc[last]
    out["rsi14"] = rsi(close, 14).iloc[last]

    macd_line, signal_line, histogram = macd(close)
    out["macd"] = macd_line.iloc[last]
    out["macd_signal"] = signal_line.iloc[last]
    out["macd_histogram"] = histogram.iloc[last]

    atr_val = atr(high, low, close)
    out["atr"] = atr_val.iloc[last]
    out["atr_pct"] = (atr_val.iloc[last] / close.iloc[last] * 100) if close.iloc[last] else 0.0

    out["adx"] = adx(high, low, close).iloc[last]

    upper, middle, lower = bollinger(close)
    out["bb_upper"] = upper.iloc[last]
    out["bb_middle"] = middle.iloc[last]
    out["bb_lower"] = lower.iloc[last]
    out["bb_width_pct"] = (
        (upper.iloc[last] - lower.iloc[last]) / middle.iloc[last] * 100
        if middle.iloc[last]
        else 0.0
    )

    vwap_val = vwap(high, low, close, volume)
    out["vwap"] = vwap_val.iloc[last]

    returns_1m = close.pct_change(1)
    returns_5m = close.pct_change(5)
    returns_15m = close.pct_change(15)
    returns_1h = close.pct_change(60)
    returns_4h = close.pct_change(240)

    out["return_1m"] = returns_1m.iloc[last]
    out["return_5m"] = returns_5m.iloc[last]
    out["return_15m"] = returns_15m.iloc[last]
    out["return_1h"] = returns_1h.iloc[last]
    out["return_4h"] = returns_4h.iloc[last]

    out["realized_vol"] = realized_volatility(returns_1m).iloc[last]

    out["dist_ema21_pct"] = (
        (close.iloc[last] - ema21.iloc[last]) / ema21.iloc[last] * 100
        if ema21.iloc[last]
        else 0.0
    )
    out["dist_ema50_pct"] = (
        (close.iloc[last] - ema50.iloc[last]) / ema50.iloc[last] * 100
        if ema50.iloc[last]
        else 0.0
    )
    out["dist_ema200_pct"] = (
        (close.iloc[last] - ema200.iloc[last]) / ema200.iloc[last] * 100
        if ema200.iloc[last]
        else 0.0
    )

    out["slope_ema21"] = ema21.diff().iloc[-5:].mean()
    out["slope_ema50"] = ema50.diff().iloc[-10:].mean()

    out["range_5m"] = (high.iloc[-5:].max() - low.iloc[-5:].min()) / close.iloc[last] * 100
    out["range_15m"] = (high.iloc[-15:].max() - low.iloc[-15:].min()) / close.iloc[last] * 100
    out["range_1h"] = (high.iloc[-60:].max() - low.iloc[-60:].min()) / close.iloc[last] * 100

    return out
