from abc import ABC, abstractmethod
from typing import Any

from strategy.signal import Signal


class ExecutionBroker(ABC):
    @abstractmethod
    async def open_position(self, signal: Signal) -> dict[str, Any]:
        """Send entry order. Returns fill/position info dict."""
        raise NotImplementedError

    @abstractmethod
    async def close_position(self, position: dict[str, Any], reason: str) -> dict[str, Any]:
        """Close a position. Returns fill info dict."""
        raise NotImplementedError

    @abstractmethod
    async def get_open_positions(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    async def get_balance(self) -> float:
        raise NotImplementedError
