import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from config import Settings

from .gate_rest import GateRestClient


@dataclass
class PerpContract:
    name: str
    underlying: str
    quanto_multiplier: float
    order_size_min: int
    order_size_max: int
    order_size_step: int
    mark_type: str
    leverage_min: str
    leverage_max: str
    funding_rate: float
    contract_type: str = ""
    volume_24h_usd: float = 0.0
    is_delisting: bool = False
    is_reference_only: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_updated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def display_name(self) -> str:
        return self.name

    def quantity_for_notional(self, notional_usd: float, price: float) -> int:
        raw = notional_usd / (price * self.quanto_multiplier)
        stepped = (int(raw / self.order_size_step)) * self.order_size_step
        return max(stepped, max(self.order_size_min, 1))


class ContractDiscovery:
    def __init__(self, client: GateRestClient, settings: Settings):
        self.client = client
        self.settings = settings
        self._contracts: dict[str, PerpContract] = {}
        self._lock = asyncio.Lock()

    async def refresh(self) -> dict[str, PerpContract]:
        data = await self.client.list_contracts()
        # Fetch tickers for 24h volume/price data (contracts endpoint lacks it)
        try:
            tickers = await self.client.get_tickers()
        except Exception:
            tickers = []
        ticker_by_symbol = {t.get("contract", ""): t for t in tickers}

        contracts: dict[str, PerpContract] = {}
        for item in data:
            name = item.get("name", "")
            if not name.endswith("_USDT"):
                continue
            contract = self._parse_contract(item)
            ticker = ticker_by_symbol.get(name, {})
            contract.volume_24h_usd = self._ticker_volume_usd(ticker)
            # BTC_USDT is reference only
            if contract.name == "BTC_USDT" and self.settings.btc_reference_only:
                contract.is_reference_only = True
            contracts[name] = contract

        async with self._lock:
            self._contracts = contracts
        return dict(contracts)

    def _ticker_volume_usd(self, ticker: dict[str, Any]) -> float:
        for key in ("volume_24h_settle", "volume_24h_quote", "volume_24h_usd"):
            v = ticker.get(key)
            if v is not None:
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
        return 0.0

    def _parse_contract(self, item: dict[str, Any]) -> PerpContract:
        def parse_float(key: str, default: float = 0.0) -> float:
            val = item.get(key)
            try:
                return float(val) if val is not None else default
            except (TypeError, ValueError):
                return default

        def parse_int(key: str, default: int = 0) -> int:
            val = item.get(key)
            try:
                return int(val) if val is not None else default
            except (TypeError, ValueError):
                return default

        created_at = datetime.now(timezone.utc)
        if item.get("create_time"):
            try:
                created_at = datetime.fromtimestamp(int(item["create_time"]), tz=timezone.utc)
            except (TypeError, ValueError):
                pass

        return PerpContract(
            name=item.get("name", ""),
            underlying=item.get("underlying", ""),
            quanto_multiplier=parse_float("quanto_multiplier", 1.0),
            order_size_min=parse_int("order_size_min", 0),
            order_size_max=parse_int("order_size_max", 10_000_000),
            order_size_step=max(parse_int("order_size_step", 1), 1),
            mark_type=item.get("mark_type", "index"),
            leverage_min=item.get("leverage_min", "1"),
            leverage_max=item.get("leverage_max", "1"),
            funding_rate=parse_float("funding_rate", 0.0),
            contract_type=str(item.get("contract_type") or ""),
            volume_24h_usd=parse_float("volume_24h_usd", 0.0),
            is_delisting=bool(item.get("in_delisting")),
            created_at=created_at,
        )

    async def get_all(self) -> dict[str, PerpContract]:
        if not self._contracts:
            await self.refresh()
        return dict(self._contracts)

    async def get_tradeable(self) -> dict[str, PerpContract]:
        all_contracts = await self.get_all()
        age_min = timedelta(hours=self.settings.min_contract_age_hours)
        now = datetime.now(timezone.utc)
        whitelist = set(self.settings.symbol_whitelist_list)

        def passes_filter(c: PerpContract) -> bool:
            if c.is_reference_only:
                return False
            if c.is_delisting:
                return False
            # Non-crypto TradFi contracts (stocks, metals, commodities) have contract_type set
            if self.settings.crypto_only and c.contract_type:
                return False
            if whitelist and c.name not in whitelist:
                return False
            if c.volume_24h_usd < self.settings.min_24h_volume_usd:
                return False
            if now - c.created_at < age_min:
                return False
            return True

        return {k: v for k, v in all_contracts.items() if passes_filter(v)}

    async def get_contract(self, symbol: str) -> PerpContract | None:
        async with self._lock:
            return self._contracts.get(symbol)
