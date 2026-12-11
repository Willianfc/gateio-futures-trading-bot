import pytest

from config import Settings
from features.btc_regime import BTCRegimeTracker
from strategy.scorer import LongShortScorer


@pytest.fixture
def scorer():
    settings = Settings()
    regime = BTCRegimeTracker()
    regime.update({"regime": "NEUTRAL"})
    return LongShortScorer(settings, regime)


def test_score_bounds(scorer):
    data = {
        "ema9": 101, "ema21": 100, "ema50": 95, "ema200": 90,
        "vwap": 99, "close": 101,
        "rsi14": 55, "macd_histogram": 0.5, "adx": 30,
        "return_5m": 0.001,
        "volume_ratio_5m": 2.0, "volume_ratio_15m": 1.5, "volume_acceleration": 0.5,
        "buy_sell_ratio": 0.6, "cvd_slope": 1.0,
        "oi_delta_5m": 10.0, "return_5m": 0.002,
        "obi": 0.6, "spread_pct": 0.0003,
        "funding_rate": 0.0001,
        "liquidity_passed": True,
        "volatility_acceptable": True,
        "volatility_quality": 0.8,
        "volume_zscore": 1.0,
        "dist_ema21_pct": 0.5,
        "range_5m": 1.0,
    }
    long, short = scorer.score_symbol("ETH_USDT", data)
    assert 0 <= long <= 100
    assert 0 <= short <= 100


def test_antifomo_penalty(scorer):
    data = {
        "ema9": 101, "ema21": 100, "ema50": 95, "ema200": 90,
        "close": 101, "vwap": 99,
        "rsi14": 85, "macd_histogram": 0.5, "adx": 30,
        "return_5m": 0.05,
        "volume_ratio_5m": 2.0, "volume_ratio_15m": 1.5, "volume_acceleration": 0.5,
        "buy_sell_ratio": 0.6, "cvd_slope": 1.0,
        "oi_delta_5m": 10.0,
        "obi": 0.6, "spread_pct": 0.0003,
        "funding_rate": 0.0015,
        "liquidity_passed": True,
        "volatility_acceptable": True,
        "volatility_quality": 0.8,
        "volume_zscore": 1.0,
        "dist_ema21_pct": 5.0,
        "range_5m": 7.0,
    }
    long, _ = scorer.score_symbol("ETH_USDT", data)
    assert long < 50
