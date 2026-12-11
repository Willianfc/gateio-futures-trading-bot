import asyncio
import json
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from config import Settings

from .candles import CandleStore, parse_ws_candle
from .contract_stats import ContractStats
from .orderbook import OrderBook
from .trades import TradeFlow

logger = logging.getLogger(__name__)


@dataclass
class SymbolState:
    symbol: str
    candles: dict[str, CandleStore] = field(default_factory=lambda: defaultdict(lambda: CandleStore(500)))
    orderbook: OrderBook = field(default=None)  # type: ignore
    trades: TradeFlow = field(default_factory=TradeFlow)
    stats: ContractStats = field(default_factory=ContractStats)
    book_ticker: dict[str, Any] = field(default_factory=dict)
    last_update_time: float = 0.0

    def __post_init__(self):
        if self.orderbook is None:
            self.orderbook = OrderBook(self.symbol)

    def is_stale(self, max_age: float = 60.0) -> bool:
        return (time.monotonic() - self.last_update_time) > max_age


class MarketStateManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.states: dict[str, SymbolState] = {}
        self._lock = asyncio.Lock()
        self._subscribers: list[asyncio.Queue] = []
        # Callback(symbol) -> awaitable, rebuilds an unsynced order book via REST
        self.book_resync: Callable[[str], Awaitable[None]] | None = None
        self._resyncing: set[str] = set()

    async def ensure_symbol(self, symbol: str) -> SymbolState:
        async with self._lock:
            if symbol not in self.states:
                self.states[symbol] = SymbolState(symbol)
            return self.states[symbol]

    # Channel symbol fields:
    #   futures.candlesticks -> result[i]["n"] = "1m_ETH_USDT"
    #   futures.trades       -> result[i]["contract"]
    #   futures.book_ticker  -> result["s"]
    #   futures.order_book_update -> result["s"]
    #   futures.contract_stats    -> result["contract"] (fallback "s")
    async def handle_candlesticks(self, msg: dict[str, Any]):
        result = msg.get("result")
        if not isinstance(result, list):
            return
        for payload in result:
            try:
                name = str(payload.get("n", ""))
                if "_" not in name:
                    continue
                interval, symbol = name.split("_", 1)
                state = await self.ensure_symbol(symbol)
                candle = parse_ws_candle(payload)
                state.candles[interval].add(candle)
                state.last_update_time = time.monotonic()
            except Exception as exc:
                logger.warning(f"Failed to parse candle: {exc}")

    async def handle_trades(self, msg: dict[str, Any]):
        result = msg.get("result")
        if not isinstance(result, list) or not result:
            return
        symbol = result[0].get("contract") or result[0].get("s")
        if not symbol:
            return
        state = await self.ensure_symbol(str(symbol))
        state.trades.ingest_ws_batch(result)
        state.last_update_time = time.monotonic()

    async def handle_book_ticker(self, msg: dict[str, Any]):
        result = msg.get("result")
        if not isinstance(result, dict):
            return
        symbol = result.get("s")
        if not symbol:
            return
        state = await self.ensure_symbol(str(symbol))
        state.book_ticker = result
        state.last_update_time = time.monotonic()

    async def handle_order_book_update(self, msg: dict[str, Any]):
        result = msg.get("result")
        if not isinstance(result, dict):
            return
        symbol = result.get("s")
        if not symbol:
            return
        state = await self.ensure_symbol(str(symbol))
        ok = state.orderbook.apply_update(result)
        state.last_update_time = time.monotonic()
        if not ok and self.book_resync and str(symbol) not in self._resyncing:
            self._resyncing.add(str(symbol))
            logger.warning(f"OrderBook sync lost for {symbol}, rebuilding via REST")

            async def _resync(sym: str):
                try:
                    await self.book_resync(sym)
                finally:
                    self._resyncing.discard(sym)

            asyncio.create_task(_resync(str(symbol)))

    async def handle_contract_stats(self, msg: dict[str, Any]):
        result = msg.get("result")
        if not isinstance(result, dict):
            return
        symbol = result.get("contract") or result.get("s") or result.get("contract_name")
        if not symbol:
            return
        state = await self.ensure_symbol(str(symbol))
        state.stats.update_from_ws(result, time.monotonic())
        state.last_update_time = time.monotonic()

    async def snapshot(self) -> dict[str, dict[str, Any]]:
        async with self._lock:
            out = {}
            for sym, state in self.states.items():
                ob = state.orderbook
                out[sym] = {
                    "symbol": sym,
                    "mark_price": state.stats.mark_price or float(state.book_ticker.get("l", 0) or 0),
                    "last_price": state.stats.last_price,
                    "best_bid": ob.best_bid(),
                    "best_ask": ob.best_ask(),
                    "spread": ob.spread(),
                    "spread_pct": ob.spread_pct(),
                    "obi": ob.imbalance(),
                    "bid_depth_01": ob.depth("bid", 0.001),
                    "ask_depth_01": ob.depth("ask", 0.001),
                    "volume_24h": state.stats.volume_24h,
                    "funding_rate": state.stats.funding_rate,
                    "open_interest": state.stats.open_interest,
                    "cvd": state.trades.cvd,
                    "buy_sell_ratio": state.trades.buy_sell_ratio,
                    "trade_count": state.trades.trade_count,
                    "candle_count": sum(len(store.list()) for store in state.candles.values()),
                    "stale": state.is_stale(),
                    "book_synced": ob.synced,
                }
            return out

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.append(queue)
        return queue

    async def broadcast(self, data: dict[str, Any]):
        dead = []
        for i, q in enumerate(self._subscribers):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                dead.append(i)
        for i in reversed(dead):
            self._subscribers.pop(i)
