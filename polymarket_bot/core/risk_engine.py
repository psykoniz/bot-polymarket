"""Risk engine: exposure limits, drawdown tracking, and kill-switch logic.

Enforces position limits, daily loss limits, consecutive failure tracking,
and automatic kill-switch activation.
"""

import logging
from dataclasses import dataclass, field

from polymarket_bot.config import RiskConfig
from polymarket_bot.data.state import BotState
from polymarket_bot.observability.metrics import MetricsCollector

logger = logging.getLogger("polymarket_bot")


@dataclass
class RiskCheck:
    """Result of a risk check."""

    passed: bool
    reason: str = ""


@dataclass
class RiskEngine:
    """Manages risk limits and kill-switch logic."""

    config: RiskConfig
    _daily_pnl: float = 0.0
    _consecutive_failures: int = 0
    _peak_equity: float = 0.0
    _current_equity: float = 0.0

    def check_order(
        self,
        state: BotState,
        size: float,
        price: float,
    ) -> RiskCheck:
        """Check if an order passes all risk gates.

        Args:
            state: Current bot state.
            size: Order size in contracts.
            price: Order price.

        Returns:
            RiskCheck indicating pass/fail with reason.
        """
        if state.kill_switch_active:
            return RiskCheck(passed=False, reason=f"kill_switch: {state.kill_switch_reason}")

        # Position size limit
        order_value = size * price
        total_exposure = state.get_total_exposure() + order_value
        if total_exposure > self.config.max_position_size:
            return RiskCheck(
                passed=False,
                reason=f"exposure_limit: {total_exposure:.2f} > {self.config.max_position_size}",
            )

        # Daily loss limit
        if self._daily_pnl < -self.config.max_daily_loss:
            return RiskCheck(
                passed=False,
                reason=f"daily_loss: {self._daily_pnl:.2f} < -{self.config.max_daily_loss}",
            )

        # Drawdown limit
        if self._peak_equity > 0:
            drawdown_pct = (
                (self._peak_equity - self._current_equity) / self._peak_equity * 100
            )
            if drawdown_pct > self.config.kill_switch_drawdown_pct:
                state.activate_kill_switch(f"drawdown_{drawdown_pct:.1f}pct")
                return RiskCheck(
                    passed=False,
                    reason=f"drawdown: {drawdown_pct:.1f}% > {self.config.kill_switch_drawdown_pct}%",
                )

        return RiskCheck(passed=True)

    def record_fill(self, pnl: float) -> None:
        """Record a trade fill and update PnL tracking.

        Args:
            pnl: Realized PnL of the trade.
        """
        self._daily_pnl += pnl
        self._current_equity += pnl
        if self._current_equity > self._peak_equity:
            self._peak_equity = self._current_equity

        if pnl < 0:
            self._consecutive_failures += 1
        else:
            self._consecutive_failures = 0

    def record_failure(self, state: BotState) -> None:
        """Record a non-fill failure (FOK reject, heartbeat miss, etc.)."""
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.config.max_consecutive_failures:
            state.activate_kill_switch(
                f"consecutive_failures_{self._consecutive_failures}"
            )
            logger.error(
                f"Kill-switch: {self._consecutive_failures} consecutive failures"
            )

    def check_heartbeat(self, state: BotState, metrics: MetricsCollector) -> None:
        """Check heartbeat status and activate kill-switch if needed."""
        if state.consecutive_heartbeat_failures >= 3:
            state.activate_kill_switch("heartbeat_failure_3x")
            logger.error("Kill-switch: 3 consecutive heartbeat failures")

    def reset_daily(self) -> None:
        """Reset daily counters (call at start of trading day)."""
        self._daily_pnl = 0.0
        self._consecutive_failures = 0
        logger.info("Risk engine daily counters reset")

    @property
    def daily_pnl(self) -> float:
        return self._daily_pnl

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures
