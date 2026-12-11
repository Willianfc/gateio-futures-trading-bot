import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

import websockets

from exchange.gate_ws import GateWebSocketClient

logger = logging.getLogger(__name__)


@dataclass
class HealthStatus:
    ws_connected: bool = False
    ws_last_message_age: float = 999.0
    data_stale: bool = True
    order_books_synced: bool = False
    api_errors_consecutive: int = 0
    kill_switch: bool = False
    reason: str = ""
    btc_stale: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


class HealthMonitor:
    def __init__(self, ws_client: GateWebSocketClient):
        self.ws_client = ws_client
        self.consecutive_api_errors = 0
        self._lock = asyncio.Lock()
        self.kill_switch = False
        self.kill_reason = ""
        self.ws_client.on("*", self._bump_ws_message)
        self._last_ws_message = 0.0

    async def _bump_ws_message(self, _msg):
        async with self._lock:
            self._last_ws_message = asyncio.get_event_loop().time()

    def _is_ws_open(self) -> bool:
        if not hasattr(self.ws_client, "ws") or self.ws_client.ws is None:
            return False
        try:
            # websockets 13+ uses state enum
            return self.ws_client.ws.state == websockets.protocol.State.OPEN
        except Exception:
            try:
                return self.ws_client.ws.state.name == "OPEN"
            except Exception:
                return False

    async def status(self) -> HealthStatus:
        now = asyncio.get_event_loop().time()
        ws_connected = self._is_ws_open()
        last_ws_age = now - self._last_ws_message if self._last_ws_message else 999.0

        return HealthStatus(
            ws_connected=ws_connected,
            ws_last_message_age=last_ws_age,
            data_stale=last_ws_age > 60.0,
            order_books_synced=False,  # set by caller
            api_errors_consecutive=self.consecutive_api_errors,
            kill_switch=self.kill_switch,
            reason=self.kill_reason,
        )

    def activate_kill_switch(self, reason: str):
        self.kill_switch = True
        self.kill_reason = reason
        logger.critical(f"KILL SWITCH ACTIVATED: {reason}")

    def deactivate_kill_switch(self):
        self.kill_switch = False
        self.kill_reason = ""
        logger.warning("Kill switch deactivated")

    def record_api_error(self):
        self.consecutive_api_errors += 1
        if self.consecutive_api_errors >= 3:
            self.activate_kill_switch("3 consecutive API errors")

    def record_api_success(self):
        self.consecutive_api_errors = 0
