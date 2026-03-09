"""Base strategy interface.

All strategies inherit from BaseStrategy and implement evaluate().
The pipeline is: signal → cost_gate → risk_gate → execution.
"""

import abc
from dataclasses import dataclass, field
from typing import Any

from polymarket_bot.data.state import BotState
from polymarket_bot.utils.timestamps import epoch_ms


@dataclass
class Signal:
    """Trading signal produced by a strategy."""

    strategy: str
    market_id: str
    token_id: str
    direction: str  # "BUY_YES", "BUY_NO", "SELL_YES", "SELL_NO"
    side: str  # "BUY" or "SELL"
    price: float
    size: float
    edge_bps: float
    confidence: float  # 0.0 to 1.0
    timestamp_ms: int = field(default_factory=epoch_ms)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_buy(self) -> bool:
        return self.side == "BUY"


class BaseStrategy(abc.ABC):
    """Abstract base class for trading strategies."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Strategy identifier."""

    @abc.abstractmethod
    def evaluate(self, state: BotState) -> Signal | None:
        """Evaluate current state and optionally produce a signal.

        Args:
            state: Current bot state with orderbooks, RTDS prices, etc.

        Returns:
            A Signal if conditions are met, None otherwise.
        """

    def __repr__(self) -> str:
        return f"<Strategy: {self.name}>"
