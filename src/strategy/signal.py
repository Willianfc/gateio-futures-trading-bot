from dataclasses import dataclass, field
from enum import Enum


class Direction(Enum):
    LONG = "LONG"
    SHORT = "SHORT"


@dataclass
class Signal:
    contract: str
    direction: Direction
    score: float
    entry_price: float
    stop_price: float
    tp1: float
    tp2: float
    tp3: float
    margin: float
    leverage: int
    size: int
    expected_risk: float
    expected_rr: float
    btc_regime: str
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "contract": self.contract,
            "direction": self.direction.value,
            "score": self.score,
            "entry_price": self.entry_price,
            "stop_price": self.stop_price,
            "tp1": self.tp1,
            "tp2": self.tp2,
            "tp3": self.tp3,
            "margin": self.margin,
            "leverage": self.leverage,
            "size": self.size,
            "expected_risk": self.expected_risk,
            "expected_rr": self.expected_rr,
            "btc_regime": self.btc_regime,
            "metadata": self.metadata,
        }
