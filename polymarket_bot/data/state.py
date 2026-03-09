"""Centralized bot state — single source of truth.

All modules read from and write to BotState. State is kept in memory
for low-latency access. No persistence layer yet (backlog item).
"""

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class OrderBookLevel:
    """Single price level in the orderbook."""

    price: float
    size: float


@dataclass
class OrderBook:
    """L2 orderbook snapshot for a token."""

    token_id: str
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)
    timestamp_ms: int = 0

    @property
    def best_bid(self) -> float | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return self.asks[0].price if self.asks else None

    @property
    def midpoint(self) -> float | None:
        if self.best_bid is not None and self.best_ask is not None:
            return (self.best_bid + self.best_ask) / 2
        return None

    @property
    def spread(self) -> float | None:
        if self.best_bid is not None and self.best_ask is not None:
            return self.best_ask - self.best_bid
        return None


@dataclass
class MarketInfo:
    """Discovered market metadata."""

    condition_id: str
    question: str
    token_id_yes: str
    token_id_no: str
    end_date: str
    active: bool
    fees_enabled: bool
    fee_rate_bps: float
    tick_size: float
    neg_risk: bool
    tags: list[str] = field(default_factory=list)
    min_tick_size: float = 0.01
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Position:
    """Current position in a market."""

    token_id: str
    market_id: str
    side: str  # "YES" or "NO"
    size: float
    avg_price: float
    unrealized_pnl: float = 0.0


@dataclass
class RTDSPrice:
    """A single RTDS crypto price observation."""

    symbol: str
    price: float
    timestamp_ms: int
    source: str = "rtds"


@dataclass
class BotState:
    """Centralized mutable state for the trading bot.

    Single source of truth. All modules read/write through this object.
    """

    # Orderbooks keyed by token_id
    orderbooks: dict[str, OrderBook] = field(default_factory=dict)

    # Discovered markets keyed by condition_id
    markets: dict[str, MarketInfo] = field(default_factory=dict)

    # Active positions keyed by token_id
    positions: dict[str, Position] = field(default_factory=dict)

    # RTDS price history keyed by symbol, newest first
    rtds_prices: dict[str, deque[RTDSPrice]] = field(default_factory=dict)

    # Max RTDS history entries per symbol
    rtds_max_history: int = 600

    # Connection status
    ws_market_connected: bool = False
    ws_user_connected: bool = False
    ws_rtds_connected: bool = False

    # Kill switch
    kill_switch_active: bool = False
    kill_switch_reason: str = ""

    # Heartbeat
    last_heartbeat_ms: int = 0
    consecutive_heartbeat_failures: int = 0

    def update_orderbook(
        self,
        token_id: str,
        bids: list[dict[str, float]],
        asks: list[dict[str, float]],
        timestamp_ms: int | None = None,
    ) -> None:
        """Update orderbook for a token from raw bid/ask dicts."""
        ts = timestamp_ms or int(time.time() * 1000)
        self.orderbooks[token_id] = OrderBook(
            token_id=token_id,
            bids=[OrderBookLevel(price=b["price"], size=b["size"]) for b in bids],
            asks=[OrderBookLevel(price=a["price"], size=a["size"]) for a in asks],
            timestamp_ms=ts,
        )

    def update_rtds(self, symbol: str, price: float, timestamp_ms: int | None = None) -> None:
        """Append an RTDS price observation."""
        ts = timestamp_ms or int(time.time() * 1000)
        if symbol not in self.rtds_prices:
            self.rtds_prices[symbol] = deque(maxlen=self.rtds_max_history)
        self.rtds_prices[symbol].appendleft(RTDSPrice(symbol=symbol, price=price, timestamp_ms=ts))

    def get_latest_rtds(self, symbol: str) -> RTDSPrice | None:
        """Return the most recent RTDS price for a symbol."""
        prices = self.rtds_prices.get(symbol)
        return prices[0] if prices else None

    def get_rtds_window(self, symbol: str, window_ms: int) -> list[RTDSPrice]:
        """Return RTDS prices within a time window (most recent first)."""
        prices = self.rtds_prices.get(symbol)
        if not prices:
            return []
        cutoff = int(time.time() * 1000) - window_ms
        return [p for p in prices if p.timestamp_ms >= cutoff]

    def activate_kill_switch(self, reason: str) -> None:
        """Activate the kill switch with a reason."""
        self.kill_switch_active = True
        self.kill_switch_reason = reason

    def get_total_exposure(self) -> float:
        """Sum of all position sizes."""
        return sum(p.size * p.avg_price for p in self.positions.values())
