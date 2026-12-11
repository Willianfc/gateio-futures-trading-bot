import logging
from typing import Any

import httpx

from config import Settings

logger = logging.getLogger(__name__)


class TelegramNotifier:
    BASE_URL = "https://api.telegram.org/bot{token}"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.token = settings.telegram_bot_token
        self.chat_id = settings.telegram_chat_id
        self.enabled = bool(self.token) and bool(self.chat_id)
        self.client = httpx.AsyncClient(timeout=15.0)

    async def send_message(self, text: str, parse_mode: str = "HTML"):
        if not self.enabled:
            logger.debug(f"[Telegram disabled] {text[:80]}...")
            return
        url = f"{self.BASE_URL.format(token=self.token)}/sendMessage"
        try:
            resp = await self.client.post(
                url,
                json={"chat_id": self.chat_id, "text": text, "parse_mode": parse_mode},
            )
            resp.raise_for_status()
        except Exception as exc:
            logger.warning(f"Telegram send failed: {exc}")

    async def send_signal(self, signal):
        from .messages import format_signal_message

        text = format_signal_message(signal)
        await self.send_message(text)

    async def send_entry_filled(self, signal, fill: dict[str, Any]):
        text = (
            f"🚀 <b>ENTRY SENT</b>\n"
            f"PAIR: {signal.contract}\n"
            f"SIDE: {signal.direction.value}\n"
            f"SIZE: {signal.size}\n"
            f"EXPECTED PRICE: {signal.entry_price:.6f}\n"
            f"FILL STATUS: {fill.get('status', 'unknown')}"
        )
        await self.send_message(text)

    async def send_position_closed(self, position: dict[str, Any], day_pnl: float | None = None):
        net = position.get("net_pnl", 0) or 0
        result_icon = "✅ GAIN" if net > 0 else "❌ LOSS"
        text = (
            f"🏁 <b>POSITION CLOSED — {result_icon}</b>\n"
            f"PAIR: {position.get('contract')}\n"
            f"SIDE: {position.get('direction', '')}\n"
            f"ENTRY: {position.get('entry_price', 0):.6f}\n"
            f"EXIT: {position.get('exit_price', 0):.6f}\n"
            f"GROSS PNL: ${position.get('gross_pnl', 0):.3f}\n"
            f"FEES: ${position.get('fees', 0):.3f}\n"
            f"NET PNL: ${net:+.3f}\n"
            f"REASON: {position.get('close_reason', '')}"
        )
        if day_pnl is not None:
            text += f"\nDAY TOTAL: ${day_pnl:+.2f}"
        await self.send_message(text)

    async def send_cycle_complete(self, cycle_data: dict[str, Any]):
        text = (
            f"📊 <b>CYCLE COMPLETE</b>\n"
            f"TRADE 1: {cycle_data.get('position_1_contract', '')} ${cycle_data.get('position_1_pnl', 0):.3f}\n"
            f"TRADE 2: {cycle_data.get('position_2_contract', '')} ${cycle_data.get('position_2_pnl', 0):.3f}\n"
            f"NET CYCLE PNL: ${cycle_data.get('net_pnl', 0):.3f}\n"
            f"WALLET: ${self.settings.total_capital_usd:.2f}\n\n"
            f"NEXT: SCANNING FOR NEW OPPORTUNITIES"
        )
        await self.send_message(text)

    async def send_error(self, title: str, detail: str):
        text = (
            f"⚠️ <b>{title}</b>\n"
            f"<code>{str(detail)[:600]}</code>"
        )
        await self.send_message(text)

    async def close(self):
        await self.client.aclose()
