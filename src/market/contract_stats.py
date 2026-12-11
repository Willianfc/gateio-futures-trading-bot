import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ContractStats:
    mark_price: float = 0.0
    index_price: float = 0.0
    last_price: float = 0.0
    open_interest: float = 0.0
    open_interest_usd: float = 0.0
    funding_rate: float = 0.0
    lsr_taker: float = 0.0
    lsr_account: float = 0.0
    top_lsr_account: float = 0.0
    top_lsr_size: float = 0.0
    long_liq_size: float = 0.0
    long_liq_amount: float = 0.0
    long_liq_usd: float = 0.0
    short_liq_size: float = 0.0
    short_liq_amount: float = 0.0
    short_liq_usd: float = 0.0
    volume_24h: float = 0.0
    last_update: float = 0.0

    def update_from_ws(self, payload: dict[str, Any], recv_time: float):
        for key, default in [
            ("mark_price", 0.0),
            ("index_price", 0.0),
            ("last_price", 0.0),
            ("open_interest", 0.0),
            ("open_interest_usd", 0.0),
            ("funding_rate", 0.0),
            ("lsr_taker", 0.0),
            ("lsr_account", 0.0),
            ("top_lsr_account", 0.0),
            ("top_lsr_size", 0.0),
            ("long_liq_size", 0.0),
            ("long_liq_amount", 0.0),
            ("long_liq_usd", 0.0),
            ("short_liq_size", 0.0),
            ("short_liq_amount", 0.0),
            ("short_liq_usd", 0.0),
        ]:
            value = payload.get(key)
            if value is not None:
                try:
                    setattr(self, key, float(value))
                except (TypeError, ValueError):
                    pass
        self.last_update = recv_time

    def update_from_ticker(self, ticker: dict[str, Any], recv_time: float):
        # REST /futures/usdt/tickers fields:
        #   last, mark_price, index_price, funding_rate,
        #   total_size (open interest in contracts), volume_24h_settle (USD)
        for key, field in [
            ("mark_price", "mark_price"),
            ("index_price", "index_price"),
            ("last_price", "last"),
            ("funding_rate", "funding_rate"),
            ("open_interest", "total_size"),
            ("volume_24h", "volume_24h_settle"),
        ]:
            value = ticker.get(field)
            if value not in (None, ""):
                try:
                    setattr(self, key, float(value))
                except (TypeError, ValueError):
                    pass
        self.last_update = recv_time
