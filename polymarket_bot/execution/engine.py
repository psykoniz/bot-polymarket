"""Execution engine: order placement in taker/maker/dry-run/dual modes.

Pipeline: signal → cost_gate → risk_gate → execution → post_trade → log.
Dry-run mode simulates all steps without sending real orders.
"""

import logging
from dataclasses import dataclass
from typing import Any

from polymarket_bot.config import TradingConfig
from polymarket_bot.core.api_client import BaseApiClient, OrderRequest, OrderResponse
from polymarket_bot.core.cost_model import CostEstimate, CostModel
from polymarket_bot.core.risk_engine import RiskEngine
from polymarket_bot.data.state import BotState
from polymarket_bot.observability.logger import log_event
from polymarket_bot.observability.metrics import MetricsCollector, SignalRecord, TradeRecord
from polymarket_bot.strategies.base import Signal
from polymarket_bot.utils.timestamps import epoch_ms, monotonic_us, latency_us

logger = logging.getLogger("polymarket_bot")


@dataclass
class ExecutionResult:
    """Result of executing a signal."""

    signal: Signal
    cost: CostEstimate
    risk_passed: bool
    cost_passed: bool
    executed: bool
    order_response: OrderResponse | None = None
    mode: str = "dry-run"
    latency_us: int = 0


class ExecutionEngine:
    """Manages the full execution pipeline from signal to order."""

    def __init__(
        self,
        trading_config: TradingConfig,
        cost_model: CostModel,
        risk_engine: RiskEngine,
        api_client: BaseApiClient,
        metrics: MetricsCollector,
    ) -> None:
        self._trading = trading_config
        self._cost = cost_model
        self._risk = risk_engine
        self._api = api_client
        self._metrics = metrics

    async def execute(self, signal: Signal, state: BotState) -> ExecutionResult:
        """Execute the full pipeline for a signal.

        Steps:
        1. Estimate costs
        2. Check cost gate (edge > costs + safety)
        3. Check risk gate (position limits, drawdown)
        4. Place order (or simulate in dry-run)
        5. Record metrics and log

        Args:
            signal: Trading signal to execute.
            state: Current bot state.

        Returns:
            ExecutionResult with full details.
        """
        start = monotonic_us()

        # Step 1: Cost estimation
        book = state.orderbooks.get(signal.token_id)
        best_bid = book.best_bid if book else None
        best_ask = book.best_ask if book else None

        cost = self._cost.estimate(
            price=signal.price,
            size=signal.size,
            side=signal.side,
            best_bid=best_bid,
            best_ask=best_ask,
            execution_style=self._trading.execution_style,
        )

        # Step 2: Cost gate
        cost_passed = self._cost.is_profitable(signal.edge_bps, cost)
        if not cost_passed:
            self._record_signal(signal, cost, cost_passed=False, risk_passed=False, executed=False)
            log_event(logger, "signal_rejected_cost", {
                "strategy": signal.strategy,
                "market": signal.market_id,
                "edge_bps": signal.edge_bps,
                "total_cost_bps": cost.total_bps,
            })
            return ExecutionResult(
                signal=signal, cost=cost, risk_passed=False,
                cost_passed=False, executed=False,
                latency_us=latency_us(start),
            )

        # Step 3: Risk gate
        risk_check = self._risk.check_order(state, signal.size, signal.price)
        if not risk_check.passed:
            self._record_signal(signal, cost, cost_passed=True, risk_passed=False, executed=False)
            log_event(logger, "signal_rejected_risk", {
                "strategy": signal.strategy,
                "market": signal.market_id,
                "reason": risk_check.reason,
            })
            return ExecutionResult(
                signal=signal, cost=cost, risk_passed=False,
                cost_passed=True, executed=False,
                latency_us=latency_us(start),
            )

        # Step 4: Execute
        mode = self._trading.execution_style
        order_response: OrderResponse | None = None

        if self._trading.is_dry_run:
            order_response = self._simulate_order(signal)
            log_event(logger, "dry_run_order", {
                "strategy": signal.strategy,
                "market": signal.market_id,
                "direction": signal.direction,
                "price": signal.price,
                "size": signal.size,
                "edge_bps": signal.edge_bps,
                "cost_bps": cost.total_bps,
            })
        else:
            order_response = await self._place_real_order(signal, mode)

        executed = order_response is not None and order_response.status != "REJECTED"

        # Step 5: Record
        self._record_signal(signal, cost, cost_passed=True, risk_passed=True, executed=executed)
        self._record_trade(signal, cost, order_response, mode)

        elapsed = latency_us(start)
        log_event(logger, "execution_complete", {
            "strategy": signal.strategy,
            "market": signal.market_id,
            "mode": mode,
            "executed": executed,
            "latency_us": elapsed,
        })

        return ExecutionResult(
            signal=signal, cost=cost, risk_passed=True,
            cost_passed=True, executed=executed,
            order_response=order_response, mode=mode,
            latency_us=elapsed,
        )

    def _simulate_order(self, signal: Signal) -> OrderResponse:
        """Simulate an order fill in dry-run mode."""
        return OrderResponse(
            order_id=f"dry-run-{epoch_ms()}",
            status="SIMULATED",
            filled_size=signal.size,
            avg_fill_price=signal.price,
            fee=0.0,
        )

    async def _place_real_order(self, signal: Signal, mode: str) -> OrderResponse:
        """Place a real order via the API client."""
        if mode == "dual":
            # Dual mode: try taker first, fallback to maker
            return await self._place_dual(signal)

        order_type = "GTC" if mode == "maker" else "FOK"
        order = OrderRequest(
            token_id=signal.token_id,
            side=signal.side,
            price=signal.price,
            size=signal.size,
            order_type=order_type,
            time_in_force=order_type,
        )

        response = await self._api.place_order(order)
        log_event(logger, "order_placed", {
            "order_id": response.order_id,
            "status": response.status,
            "mode": mode,
        })
        return response

    async def _place_dual(self, signal: Signal) -> OrderResponse:
        """Dual mode: place FOK taker, if not filled try GTC maker."""
        # Try taker first
        taker_order = OrderRequest(
            token_id=signal.token_id,
            side=signal.side,
            price=signal.price,
            size=signal.size,
            order_type="FOK",
            time_in_force="FOK",
        )
        taker_resp = await self._api.place_order(taker_order)

        if taker_resp.status in ("MATCHED", "FILLED", "LIVE"):
            log_event(logger, "dual_taker_filled", {"order_id": taker_resp.order_id})
            return taker_resp

        # Fallback to maker
        maker_order = OrderRequest(
            token_id=signal.token_id,
            side=signal.side,
            price=signal.price,
            size=signal.size,
            order_type="GTC",
            time_in_force="GTC",
        )
        maker_resp = await self._api.place_order(maker_order)
        log_event(logger, "dual_maker_posted", {"order_id": maker_resp.order_id})
        return maker_resp

    def _record_signal(
        self,
        signal: Signal,
        cost: CostEstimate,
        cost_passed: bool,
        risk_passed: bool,
        executed: bool,
    ) -> None:
        """Record a signal evaluation in metrics."""
        self._metrics.record_signal(SignalRecord(
            timestamp_ms=epoch_ms(),
            strategy=signal.strategy,
            market_id=signal.market_id,
            direction=signal.direction,
            edge_bps=signal.edge_bps,
            total_cost_bps=cost.total_bps,
            passed_cost_gate=cost_passed,
            passed_risk_gate=risk_passed,
            executed=executed,
        ))

    def _record_trade(
        self,
        signal: Signal,
        cost: CostEstimate,
        response: OrderResponse | None,
        mode: str,
    ) -> None:
        """Record a trade in metrics."""
        if response is None:
            return
        self._metrics.record_trade(TradeRecord(
            timestamp_ms=epoch_ms(),
            market_id=signal.market_id,
            side=signal.side,
            token_id=signal.token_id,
            price=signal.price,
            size=signal.size,
            fee=response.fee,
            mode=mode,
            filled=response.filled_size > 0,
            fill_price=response.avg_fill_price if response.filled_size > 0 else None,
        ))
