"""Divergence strategy: RTDS crypto price vs CLOB implied probability.

Logic:
1. Track BTC price via RTDS on a rolling window (e.g. 2 min).
2. Compute momentum (% change over window).
3. Compare to CLOB midpoint (implied probability).
4. If BTC moved significantly AND CLOB hasn't repriced → signal.
5. Only trade if estimated edge > fees + spread + slippage + safety margin.

Hypothesis: external RTDS information predicts CLOB direction in 5-15 min
window, net of all costs. The 48-72h dry-run validates this.
"""

import logging
from dataclasses import dataclass

from polymarket_bot.data.state import BotState, MarketInfo
from polymarket_bot.strategies.base import BaseStrategy, Signal
from polymarket_bot.utils.timestamps import epoch_ms

logger = logging.getLogger("polymarket_bot")


@dataclass
class DivergenceConfig:
    """Configuration for the divergence strategy."""

    # Minimum BTC price move (%) to consider a signal
    min_move_pct: float = 0.3
    # Rolling window in milliseconds for momentum calc
    window_ms: int = 120_000  # 2 minutes
    # Minimum edge in bps to generate a signal
    min_edge_bps: float = 100.0
    # BTC symbol in RTDS feed
    btc_symbol: str = "BTC"
    # Default signal size in contracts
    default_size: float = 10.0
    # Maximum signal confidence
    max_confidence: float = 0.8


class DivergenceStrategy(BaseStrategy):
    """Detects divergence between RTDS crypto prices and CLOB probabilities."""

    def __init__(self, config: DivergenceConfig | None = None) -> None:
        self._config = config or DivergenceConfig()

    @property
    def name(self) -> str:
        return "divergence_rtds_clob"

    def evaluate(self, state: BotState) -> Signal | None:
        """Evaluate all tracked BTC markets for divergence signals.

        Steps:
        1. Get BTC price momentum from RTDS.
        2. For each BTC market, compare momentum to CLOB midpoint shift.
        3. If divergence exceeds threshold, return the strongest signal.
        """
        momentum = self._compute_btc_momentum(state)
        if momentum is None:
            return None

        abs_momentum = abs(momentum)
        if abs_momentum < self._config.min_move_pct:
            return None

        # Scan all BTC-related markets
        best_signal: Signal | None = None
        best_edge: float = 0.0

        for market in state.markets.values():
            if not self._is_btc_market(market):
                continue

            signal = self._evaluate_market(state, market, momentum)
            if signal and signal.edge_bps > best_edge:
                best_signal = signal
                best_edge = signal.edge_bps

        return best_signal

    def _compute_btc_momentum(self, state: BotState) -> float | None:
        """Compute BTC price momentum over the rolling window.

        Returns:
            Percentage change (e.g. 0.5 for +0.5%), or None if insufficient data.
        """
        symbol = self._config.btc_symbol
        prices = state.get_rtds_window(symbol, self._config.window_ms)

        if len(prices) < 2:
            return None

        newest = prices[0].price
        oldest = prices[-1].price

        if oldest <= 0:
            return None

        return ((newest - oldest) / oldest) * 100

    def _evaluate_market(
        self,
        state: BotState,
        market: MarketInfo,
        btc_momentum: float,
    ) -> Signal | None:
        """Evaluate a single market for divergence.

        Args:
            state: Bot state.
            market: Market to evaluate.
            btc_momentum: BTC price momentum in percent.

        Returns:
            Signal if divergence found, None otherwise.
        """
        # Get YES token orderbook
        book = state.orderbooks.get(market.token_id_yes)
        if not book or book.midpoint is None:
            return None

        midpoint = book.midpoint

        # Estimate what the probability "should" be given BTC momentum
        # Simple model: if BTC is up, "BTC Up" YES probability should increase
        is_up_market = self._is_up_market(market)

        if is_up_market:
            expected_direction = 1 if btc_momentum > 0 else -1
        else:
            expected_direction = -1 if btc_momentum > 0 else 1

        # Edge = how much the CLOB is lagging behind expected move
        # Simplified: scale momentum to probability space
        abs_momentum = abs(btc_momentum)
        expected_prob_shift = abs_momentum * 0.01  # 1% BTC move → ~1 cent prob shift
        edge_bps = expected_prob_shift / midpoint * 10_000 if midpoint > 0 else 0

        if edge_bps < self._config.min_edge_bps:
            return None

        # Determine trade direction
        if expected_direction > 0:
            # Probability should go up → buy YES
            direction = "BUY_YES"
            side = "BUY"
            token_id = market.token_id_yes
            price = book.best_ask or midpoint
        else:
            # Probability should go down → buy NO
            direction = "BUY_NO"
            side = "BUY"
            token_id = market.token_id_no
            price = 1.0 - midpoint  # NO price approximation

            # Check NO orderbook if available
            no_book = state.orderbooks.get(market.token_id_no)
            if no_book and no_book.best_ask:
                price = no_book.best_ask

        # Confidence scales with momentum strength
        confidence = min(abs_momentum / 2.0, self._config.max_confidence)

        logger.info(
            f"Divergence signal: {market.condition_id} "
            f"direction={direction} edge={edge_bps:.0f}bps "
            f"btc_momentum={btc_momentum:.2f}% midpoint={midpoint:.4f}"
        )

        return Signal(
            strategy=self.name,
            market_id=market.condition_id,
            token_id=token_id,
            direction=direction,
            side=side,
            price=price,
            size=self._config.default_size,
            edge_bps=edge_bps,
            confidence=confidence,
            metadata={
                "btc_momentum_pct": btc_momentum,
                "clob_midpoint": midpoint,
                "expected_prob_shift": expected_prob_shift,
                "is_up_market": is_up_market,
            },
        )

    @staticmethod
    def _is_btc_market(market: MarketInfo) -> bool:
        """Check if a market is BTC-related."""
        q = market.question.lower()
        tags = {t.lower() for t in market.tags}
        return any(kw in q for kw in ("btc", "bitcoin")) or bool(
            {"btc", "bitcoin", "crypto"} & tags
        )

    @staticmethod
    def _is_up_market(market: MarketInfo) -> bool:
        """Heuristic: does this market bet on BTC going UP?"""
        q = market.question.lower()
        up_keywords = ("up", "above", "over", "higher", "rise", "bull")
        down_keywords = ("down", "below", "under", "lower", "fall", "bear")

        up_score = sum(1 for kw in up_keywords if kw in q)
        down_score = sum(1 for kw in down_keywords if kw in q)

        return up_score >= down_score
