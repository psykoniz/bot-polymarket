"""Cost model: fee estimation for both US and International platforms.

US: flat 0.10% taker fee, 0.10% maker rebate on total contract premium.
International: dynamic fee curve f(p) = C * p * feeRate * (p * (1-p))^exponent.

All costs returned in basis points (bps) for uniform comparison.
"""

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("polymarket_bot")

# International fee curve defaults (can be overridden by dynamic fetch)
DEFAULT_FEE_RATE_BPS = 200  # 2% base rate
DEFAULT_FEE_EXPONENT = 1.0


@dataclass
class CostEstimate:
    """Breakdown of estimated trade costs in basis points."""

    fee_bps: float
    spread_bps: float
    slippage_bps: float
    total_bps: float
    maker_rebate_bps: float = 0.0

    @property
    def net_cost_bps(self) -> float:
        """Total cost minus any maker rebate."""
        return self.total_bps - self.maker_rebate_bps


class CostModel:
    """Estimates total trade cost including fees, spread, and slippage."""

    def __init__(
        self,
        platform: str = "international",
        safety_margin_bps: float = 50.0,
    ) -> None:
        self.platform = platform
        self.safety_margin_bps = safety_margin_bps
        self._fee_rate_bps: float = DEFAULT_FEE_RATE_BPS
        self._fee_exponent: float = DEFAULT_FEE_EXPONENT

    def update_fee_rate(self, fee_rate_bps: float) -> None:
        """Update the dynamic fee rate from API.

        Args:
            fee_rate_bps: Fee rate in basis points from the API.
        """
        self._fee_rate_bps = fee_rate_bps
        logger.info(f"Fee rate updated: {fee_rate_bps} bps")

    def estimate(
        self,
        price: float,
        size: float,
        side: str,
        best_bid: float | None = None,
        best_ask: float | None = None,
        execution_style: str = "taker",
    ) -> CostEstimate:
        """Estimate total cost for a trade.

        Args:
            price: Target price (probability 0-1).
            size: Number of contracts.
            side: 'BUY' or 'SELL'.
            best_bid: Best bid price from orderbook.
            best_ask: Best ask price from orderbook.
            execution_style: 'taker' or 'maker'.

        Returns:
            CostEstimate with breakdown in bps.
        """
        if self.platform == "us":
            return self._estimate_us(price, size, execution_style, best_bid, best_ask)
        return self._estimate_international(price, size, execution_style, best_bid, best_ask)

    def _estimate_us(
        self,
        price: float,
        size: float,
        execution_style: str,
        best_bid: float | None,
        best_ask: float | None,
    ) -> CostEstimate:
        """US platform: flat 10 bps taker, -10 bps maker rebate."""
        if execution_style == "maker":
            fee_bps = 0.0
            rebate_bps = 10.0
        else:
            fee_bps = 10.0
            rebate_bps = 0.0

        spread_bps = self._estimate_spread_bps(price, best_bid, best_ask)
        slippage_bps = self._estimate_slippage_bps(size)

        total = fee_bps + spread_bps + slippage_bps
        return CostEstimate(
            fee_bps=fee_bps,
            spread_bps=spread_bps,
            slippage_bps=slippage_bps,
            total_bps=total,
            maker_rebate_bps=rebate_bps,
        )

    def _estimate_international(
        self,
        price: float,
        size: float,
        execution_style: str,
        best_bid: float | None,
        best_ask: float | None,
    ) -> CostEstimate:
        """International platform: dynamic fee curve."""
        fee_bps = self._international_fee_bps(price)

        if execution_style == "maker":
            fee_bps *= 0.5  # Maker pays less (approximate)

        spread_bps = self._estimate_spread_bps(price, best_bid, best_ask)
        slippage_bps = self._estimate_slippage_bps(size)

        total = fee_bps + spread_bps + slippage_bps
        return CostEstimate(
            fee_bps=fee_bps,
            spread_bps=spread_bps,
            slippage_bps=slippage_bps,
            total_bps=total,
        )

    def _international_fee_bps(self, price: float) -> float:
        """Calculate international fee in bps using the fee curve.

        fee = price * feeRate * (price * (1 - price)) ^ exponent
        Expressed as bps of notional.
        """
        if price <= 0 or price >= 1:
            return 0.0
        fee_fraction = price * (self._fee_rate_bps / 10_000) * (
            (price * (1 - price)) ** self._fee_exponent
        )
        return fee_fraction * 10_000 / price  # Convert to bps of notional

    def _estimate_spread_bps(
        self,
        price: float,
        best_bid: float | None,
        best_ask: float | None,
    ) -> float:
        """Estimate half-spread cost in bps."""
        if best_bid is not None and best_ask is not None and price > 0:
            half_spread = (best_ask - best_bid) / 2
            return (half_spread / price) * 10_000
        return 50.0  # Default 50 bps if no orderbook data

    def _estimate_slippage_bps(self, size: float) -> float:
        """Estimate slippage based on order size."""
        if size <= 10:
            return 5.0
        if size <= 50:
            return 15.0
        if size <= 100:
            return 30.0
        return 50.0

    def is_profitable(self, edge_bps: float, cost: CostEstimate) -> bool:
        """Check if estimated edge exceeds total cost + safety margin.

        Args:
            edge_bps: Estimated signal edge in basis points.
            cost: Cost estimate.

        Returns:
            True if trade is profitable after costs.
        """
        return edge_bps > cost.net_cost_bps + self.safety_margin_bps
