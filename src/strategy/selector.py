import asyncio
import logging
from typing import Any

import numpy as np

from config import Settings
from exchange.contracts import PerpContract
from features.btc_regime import BTCRegimeTracker
from features.technical import compute_indicators
from features.volume import compute_volume_features
from features.trade_flow import compute_trade_flow_features
from features.derivatives import DerivativesStore
from features.liquidity import check_liquidity
from features.volatility import compute_volatility_features
from market.market_state import MarketStateManager

from .scorer import LongShortScorer
from .signal import Direction, Signal

logger = logging.getLogger(__name__)


class CandidateSelector:
    def __init__(
        self,
        settings: Settings,
        market: MarketStateManager,
        scorer: LongShortScorer,
        derivatives: DerivativesStore,
        contracts: dict[str, PerpContract],
    ):
        self.settings = settings
        self.market = market
        self.scorer = scorer
        self.derivatives = derivatives
        self.contracts = contracts
        self._lock = asyncio.Lock()
        # Top scores from last scan: [(symbol, direction, score)]
        self.top_scores: list[tuple[str, str, float]] = []
        # Per-symbol raw scores from last scan: {symbol: (long_score, short_score)}
        self.score_map: dict[str, tuple[float, float]] = {}

    async def evaluate_all(self) -> list[Signal]:
        signals: list[Signal] = []
        scored: list[tuple[str, str, float, float, float]] = []
        snapshot = await self.market.snapshot()
        for symbol, state in self.market.states.items():
            contract = self.contracts.get(symbol)
            if not contract:
                continue
            try:
                signal = await self._evaluate_symbol(symbol, state, contract, snapshot, collect=scored)
                if signal:
                    signals.append(signal)
            except Exception as exc:
                logger.warning(f"Evaluation failed for {symbol}: {exc}")
        self.score_map = {s: (ls, ss) for s, _, _, ls, ss in scored}
        self.top_scores = sorted(
            [(s, d, sc) for s, d, sc, _, _ in scored],
            key=lambda x: x[2],
            reverse=True,
        )[:10]
        return signals

    async def select(self, max_positions: int | None = None) -> list[Signal]:
        max_pos = max_positions or self.settings.max_positions
        signals = await self.evaluate_all()

        # Sort by best score per direction
        signals.sort(key=lambda s: s.score, reverse=True)
        chosen: list[Signal] = []
        for sig in signals:
            if len(chosen) >= max_pos:
                break
            if sig.score < self.settings.min_entry_score:
                continue
            # Avoid highly correlated pairs
            if any(self._is_correlated(sig, c) for c in chosen):
                continue
            chosen.append(sig)
        return chosen

    async def _evaluate_symbol(
        self,
        symbol: str,
        state,
        contract: PerpContract,
        snapshot: dict[str, Any],
        collect: list[tuple[str, str, float, float, float]] | None = None,
    ) -> Signal | None:
        # BTC_USDT is reference-only — never a trade candidate
        if contract.is_reference_only:
            return None
        candles_1m = state.candles.get("1m")
        if not candles_1m or len(candles_1m.list()) < 60:
            return None

        df = self._candles_to_df(candles_1m.list(200))
        if len(df) < 60:
            return None

        tech = compute_indicators(df)
        vol = compute_volume_features(df)
        flow = compute_trade_flow_features(state.trades)
        price = float(df["close"].iloc[-1])
        price_change_pct = tech["return_5m"] * 100
        deriv = await self.derivatives.features(symbol, price_change_pct)
        liq_ok, liq_diag, liq_reason = check_liquidity(contract, state.orderbook, price, self.settings)
        vol_feat = compute_volatility_features(df, self.settings.min_atr_pct, self.settings.max_atr_pct)

        data = {
            "symbol": symbol,
            **tech,
            **vol,
            **flow,
            **deriv,
            **liq_diag,
            **vol_feat,
            "liquidity_passed": liq_ok,
            "liquidity_reason": liq_reason,
            "obi": state.orderbook.imbalance(),
            "spread_pct": state.orderbook.spread_pct(),
            "close": price,
        }

        long_score, short_score = self.scorer.score_symbol(symbol, data)
        direction = Direction.LONG if long_score >= short_score else Direction.SHORT
        score = max(long_score, short_score)

        if collect is not None:
            collect.append((symbol, direction.value, score, long_score, short_score))

        if score < self.settings.min_entry_score:
            return None
        if not liq_ok:
            return None
        if not vol_feat["volatility_acceptable"]:
            return None

        # Compute stop/targets via risk module (import here to avoid circular)
        from risk.stop import calculate_stop
        from risk.targets import calculate_targets
        from risk.position_size import calculate_position_size


        stop_price = calculate_stop(data, direction.value, self.settings)
        tp1, tp2, tp3 = calculate_targets(
            price, stop_price, direction.value, data,
            min_move_pct=self.settings.min_take_profit_pct,
        )

        size, margin, expected_risk = calculate_position_size(
            self.settings.margin_per_position_usd,
            self.settings.default_leverage,
            contract,
            price,
            stop_price,
            direction.value,
        )
        if size <= 0 or margin <= 0:
            return None

        rr = abs(tp1 - price) / abs(price - stop_price) if abs(price - stop_price) > 0 else 0

        return Signal(
            contract=symbol,
            direction=direction,
            score=score,
            entry_price=price,
            stop_price=stop_price,
            tp1=tp1,
            tp2=tp2,
            tp3=tp3,
            margin=margin,
            leverage=self.settings.default_leverage,
            size=size,
            expected_risk=expected_risk,
            expected_rr=rr,
            btc_regime=self.scorer.regime.regime,
            metadata={
                "long_score": long_score,
                "short_score": short_score,
                "indicators": data,
            },
        )

    def _candles_to_df(self, candles: list) -> Any:
        import pandas as pd

        records = [
            {
                "timestamp": c.timestamp,
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
            }
            for c in candles
        ]
        return pd.DataFrame(records)

    def _is_correlated(self, a: Signal, b: Signal) -> bool:
        # Simplified: avoid same underlying or both memecoins if same sector
        if a.contract == b.contract:
            return True
        # In v0.1 we don't compute historical correlation matrices; use heuristics
        return False
