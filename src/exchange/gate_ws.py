import asyncio
import json
import logging
from collections import defaultdict
from typing import Any, Callable

import websockets

logger = logging.getLogger(__name__)


class GateWebSocketClient:
    URL = "wss://fx-ws.gateio.ws/v4/ws/usdt"

    def __init__(self, reconnect_interval: float = 5.0):
        self.ws: websockets.WebSocketClientProtocol | None = None
        self.subscriptions: dict[str, list[str]] = defaultdict(list)
        self.handlers: dict[str, list[Callable[[dict], Any]]] = defaultdict(list)
        self._running = False
        self._reconnect_interval = reconnect_interval
        self._recv_task: asyncio.Task | None = None
        self._connected = asyncio.Event()
        self._last_pong = 0.0

    def on(self, channel: str, handler: Callable[[dict], Any]):
        self.handlers[channel].append(handler)

    async def connect(self):
        self._running = True
        while self._running:
            try:
                logger.info("Connecting to Gate.io WebSocket...")
                self.ws = await websockets.connect(self.URL)
                self._connected.set()
                logger.info("WebSocket connected")
                # resubscribe to all previous channels
                for channel, payloads in self.subscriptions.items():
                    for payload in payloads:
                        await self._send_subscribe(channel, payload)
                self._recv_task = asyncio.create_task(self._receive_loop())
                await self._recv_task
            except websockets.ConnectionClosed as exc:
                logger.warning(f"WebSocket closed: {exc}")
            except Exception as exc:
                logger.error(f"WebSocket error: {exc}")
            finally:
                self._connected.clear()
                self.ws = None
                if self._running:
                    logger.info(f"Reconnecting in {self._reconnect_interval}s...")
                    await asyncio.sleep(self._reconnect_interval)

    async def _send_subscribe(self, channel: str, payload: list[str]):
        if not self.ws:
            return
        msg = {
            "time": int(asyncio.get_event_loop().time()),
            "channel": channel,
            "event": "subscribe",
            "payload": payload,
        }
        await self.ws.send(json.dumps(msg))

    async def subscribe(self, channel: str, payload: list[str]):
        self.subscriptions[channel].append(payload)
        await self._send_subscribe(channel, payload)

    async def subscribe_candles(self, symbol: str, interval: str = "1m"):
        await self.subscribe("futures.candlesticks", [interval, symbol])

    async def subscribe_trades(self, symbol: str):
        await self.subscribe("futures.trades", [symbol])

    async def subscribe_book_ticker(self, symbol: str):
        await self.subscribe("futures.book_ticker", [symbol])

    async def subscribe_order_book_update(self, symbol: str, interval: str = "100ms", levels: str = "20"):
        await self.subscribe("futures.order_book_update", [symbol, interval, levels])

    async def subscribe_contract_stats(self, symbol: str, interval: str = "1m"):
        await self.subscribe("futures.contract_stats", [symbol, interval])

    async def _receive_loop(self):
        if not self.ws:
            return
        try:
            async for raw in self.ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                await self._dispatch(msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"Receive loop error: {exc}")

    async def _dispatch(self, msg: dict[str, Any]):
        channel = msg.get("channel", "")
        event = msg.get("event", "")
        if channel == "futures.pong" or event == "pong":
            self._last_pong = asyncio.get_event_loop().time()
            return
        if event in ("subscribe", "unsubscribe"):
            logger.debug(f"Subscription event: {msg}")
            return
        handlers = self.handlers.get(channel, []) + self.handlers.get("*", [])
        for handler in handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(msg)
                else:
                    handler(msg)
            except Exception as exc:
                logger.exception(f"Handler error on {channel}: {exc}")

    async def ping(self):
        if self.ws:
            await self.ws.send(json.dumps({"time": int(asyncio.get_event_loop().time())}))

    async def close(self):
        self._running = False
        if self._recv_task:
            self._recv_task.cancel()
        if self.ws:
            await self.ws.close()
