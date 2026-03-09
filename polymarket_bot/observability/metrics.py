"""Metrics collector for latency, fill rates, PnL, and signal quality.

All metrics are stored in memory and can be snapshotted for reporting.
"""

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TradeRecord:
    """Record of a single trade (real or simulated)."""

    timestamp_ms: int
    market_id: str
    side: str  # "BUY" or "SELL"
    token_id: str
    price: float
    size: float
    fee: float
    mode: str  # "dry-run", "taker", "maker"
    filled: bool = False
    fill_price: float | None = None
    fill_latency_us: int | None = None
    pnl: float | None = None


@dataclass
class SignalRecord:
    """Record of a signal evaluation."""

    timestamp_ms: int
    strategy: str
    market_id: str
    direction: str  # "BUY_YES", "BUY_NO", etc.
    edge_bps: float
    total_cost_bps: float
    passed_cost_gate: bool
    passed_risk_gate: bool
    executed: bool


@dataclass
class MetricsCollector:
    """Collects and aggregates trading metrics."""

    trades: list[TradeRecord] = field(default_factory=list)
    signals: list[SignalRecord] = field(default_factory=list)
    ws_latencies_us: list[int] = field(default_factory=list)
    heartbeat_failures: int = 0
    ws_reconnections: int = 0
    start_time_ms: int = field(default_factory=lambda: int(time.time() * 1000))

    def record_trade(self, trade: TradeRecord) -> None:
        """Append a trade record."""
        self.trades.append(trade)

    def record_signal(self, signal: SignalRecord) -> None:
        """Append a signal record."""
        self.signals.append(signal)

    def record_ws_latency(self, latency_us: int) -> None:
        """Record a WebSocket message latency."""
        self.ws_latencies_us.append(latency_us)

    def record_heartbeat_failure(self) -> None:
        """Increment heartbeat failure counter."""
        self.heartbeat_failures += 1

    def record_ws_reconnection(self) -> None:
        """Increment WS reconnection counter."""
        self.ws_reconnections += 1

    @property
    def total_trades(self) -> int:
        return len(self.trades)

    @property
    def filled_trades(self) -> int:
        return sum(1 for t in self.trades if t.filled)

    @property
    def fill_rate(self) -> float:
        if not self.trades:
            return 0.0
        return self.filled_trades / self.total_trades

    @property
    def total_pnl(self) -> float:
        return sum(t.pnl or 0.0 for t in self.trades)

    @property
    def total_fees(self) -> float:
        return sum(t.fee for t in self.trades)

    @property
    def total_signals(self) -> int:
        return len(self.signals)

    @property
    def signals_passed_cost_gate(self) -> int:
        return sum(1 for s in self.signals if s.passed_cost_gate)

    @property
    def signals_executed(self) -> int:
        return sum(1 for s in self.signals if s.executed)

    @property
    def avg_ws_latency_us(self) -> float:
        if not self.ws_latencies_us:
            return 0.0
        return sum(self.ws_latencies_us) / len(self.ws_latencies_us)

    @property
    def uptime_hours(self) -> float:
        elapsed_ms = int(time.time() * 1000) - self.start_time_ms
        return elapsed_ms / 3_600_000

    def snapshot(self) -> dict[str, Any]:
        """Return a summary dict for reporting."""
        return {
            "uptime_hours": round(self.uptime_hours, 2),
            "total_signals": self.total_signals,
            "signals_passed_cost_gate": self.signals_passed_cost_gate,
            "signals_executed": self.signals_executed,
            "total_trades": self.total_trades,
            "filled_trades": self.filled_trades,
            "fill_rate": round(self.fill_rate, 4),
            "total_pnl": round(self.total_pnl, 4),
            "total_fees": round(self.total_fees, 4),
            "avg_ws_latency_us": round(self.avg_ws_latency_us, 1),
            "ws_reconnections": self.ws_reconnections,
            "heartbeat_failures": self.heartbeat_failures,
        }
