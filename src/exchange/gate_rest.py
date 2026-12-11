import json
from typing import Any

import httpx

from config import Settings

from .gate_auth import GateAuth


class GateRestClient:
    BASE_URL = "https://fx-api.gateio.ws/api/v4"
    SPOT_BASE_URL = "https://api.gateio.ws/api/v4"

    def __init__(self, settings: Settings, auth: GateAuth | None = None):
        self.settings = settings
        self.auth = auth or GateAuth(settings.gate_api_key, settings.gate_api_secret)
        limits = httpx.Limits(max_connections=50, max_keepalive_connections=20)
        self.client = httpx.AsyncClient(base_url=self.BASE_URL, timeout=30.0, limits=limits)

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        signed: bool = False,
    ) -> Any:
        params = params or {}
        query_string = ""
        if params:
            # httpx will handle encoding; build query string for signature from sorted params
            sorted_items = sorted(params.items())
            query_string = "&".join(f"{k}={v}" for k, v in sorted_items)

        body_str = json.dumps(json_body) if json_body else ""

        headers: dict[str, str] = {}
        if signed:
            headers.update(
                self.auth.sign_headers(
                    method=method.upper(),
                    url_path=f"/api/v4{path}",
                    query_string=query_string,
                    body=body_str,
                )
            )

        try:
            resp = await self.client.request(
                method.upper(),
                path,
                params=params,
                content=body_str.encode("utf-8") if body_str else None,
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as exc:
            text = exc.response.text if exc.response else ""
            raise GateApiError(f"Gate API error {exc.response.status_code}: {text}") from exc
        except httpx.RequestError as exc:
            raise GateApiError(f"Gate API request error: {exc}") from exc

    # Public endpoints
    async def list_contracts(self) -> list[dict[str, Any]]:
        return await self.request("GET", "/futures/usdt/contracts")

    async def get_contract(self, symbol: str) -> dict[str, Any]:
        return await self.request("GET", f"/futures/usdt/contracts/{symbol}")

    async def get_candles(
        self,
        symbol: str,
        interval: str = "1m",
        limit: int = 500,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[list]:
        # Gate.io requires either from/to OR limit, not both.
        if not (from_ts and to_ts):
            interval_seconds = self._interval_to_seconds(interval)
            now = int(__import__("time").time())
            to_ts = now
            from_ts = to_ts - limit * interval_seconds
        params: dict[str, Any] = {
            "contract": symbol,
            "interval": interval,
            "from": from_ts,
            "to": to_ts,
        }
        return await self.request("GET", "/futures/usdt/candlesticks", params=params)

    def _interval_to_seconds(self, interval: str) -> int:
        unit = interval[-1]
        value = int(interval[:-1])
        multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
        return value * multipliers.get(unit, 60)

    async def get_order_book(self, symbol: str, limit: int = 100, interval: int = 0) -> dict[str, Any]:
        return await self.request(
            "GET",
            "/futures/usdt/order_book",
            params={"contract": symbol, "limit": limit, "interval": interval, "with_id": "true"},
        )

    async def get_contract_stats(self, symbol: str) -> dict[str, Any]:
        return await self.request("GET", "/futures/usdt/contract_stats", params={"contract": symbol})

    async def get_tickers(self, contract: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if contract:
            params["contract"] = contract
        return await self.request("GET", "/futures/usdt/tickers", params=params)

    # Private endpoints (require API key)
    async def get_account(self) -> dict[str, Any]:
        return await self.request("GET", "/futures/usdt/accounts", signed=True)

    async def get_positions(self, contract: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if contract:
            params["contract"] = contract
        return await self.request("GET", "/futures/usdt/positions", params=params, signed=True)

    async def get_open_orders(self, contract: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if contract:
            params["contract"] = contract
        return await self.request("GET", "/futures/usdt/orders", params=params, signed=True)

    async def get_my_trades(self, contract: str, limit: int = 100) -> list[dict[str, Any]]:
        return await self.request(
            "GET",
            "/futures/usdt/my_trades",
            params={"contract": contract, "limit": str(limit)},
            signed=True,
        )

    async def create_order(self, order: dict[str, Any]) -> dict[str, Any]:
        return await self.request("POST", "/futures/usdt/orders", json_body=order, signed=True)

    async def cancel_order(self, order_id: str, contract: str) -> dict[str, Any]:
        return await self.request(
            "DELETE",
            f"/futures/usdt/orders/{order_id}",
            params={"contract": contract},
            signed=True,
        )

    async def set_leverage(self, contract: str, leverage: int) -> dict[str, Any]:
        return await self.request(
            "POST",
            f"/futures/usdt/positions/{contract}/leverage",
            params={"leverage": str(leverage)},
            signed=True,
        )

    async def get_server_time(self) -> int:
        try:
            resp = await self.client.get("https://api.gateio.ws/api/v4/spot/time")
            resp.raise_for_status()
            data = resp.json()
            # Gate.io returns server time in milliseconds
            return int(data.get("server_time", 0) or 0) // 1000
        except Exception:
            return 0

    async def close(self):
        await self.client.aclose()


class GateApiError(Exception):
    pass
