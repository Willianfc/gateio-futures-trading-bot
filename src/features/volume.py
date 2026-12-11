from typing import Any

import numpy as np
import pandas as pd


def compute_volume_features(df: pd.DataFrame) -> dict[str, Any]:
    """Expects DataFrame with 'volume' and 'close'."""
    volume = df["volume"]
    close = df["close"]
    out: dict[str, Any] = {}

    out["volume_1m"] = volume.iloc[-1]
    out["volume_5m"] = volume.iloc[-5:].sum()
    out["volume_15m"] = volume.iloc[-15:].sum()
    out["volume_1h"] = volume.iloc[-60:].sum()

    mean_5m = volume.iloc[-10:-5].mean() if len(volume) >= 10 else volume.mean()
    mean_15m = volume.iloc[-30:-15].mean() if len(volume) >= 30 else volume.mean()
    mean_1h = volume.iloc[-120:-60].mean() if len(volume) >= 120 else volume.mean()

    out["volume_ratio_1m"] = volume.iloc[-1] / volume.iloc[-6:-1].mean() if volume.iloc[-6:-1].mean() > 0 else 1.0
    out["volume_ratio_5m"] = volume.iloc[-5:].sum() / (mean_5m * 5) if mean_5m > 0 else 1.0
    out["volume_ratio_15m"] = volume.iloc[-15:].sum() / (mean_15m * 15) if mean_15m > 0 else 1.0

    out["volume_acceleration"] = out["volume_ratio_5m"] - out["volume_ratio_15m"]

    rolling_mean = volume.rolling(window=20, min_periods=5).mean()
    rolling_std = volume.rolling(window=20, min_periods=5).std()
    out["volume_zscore"] = (
        (volume.iloc[-1] - rolling_mean.iloc[-1]) / rolling_std.iloc[-1]
        if rolling_std.iloc[-1] and rolling_std.iloc[-1] > 0
        else 0.0
    )

    return out
