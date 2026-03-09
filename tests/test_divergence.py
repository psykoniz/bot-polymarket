"""Tests for strategies/divergence.py."""

import time

from polymarket_bot.data.state import BotState, MarketInfo
from polymarket_bot.strategies.divergence import DivergenceConfig, DivergenceStrategy


def _setup_state() -> BotState:
    """Create a state with a BTC market and price data."""
    state = BotState()
    now_ms = int(time.time() * 1000)

    # Add a BTC Up market
    state.markets["cond_btc_up"] = MarketInfo(
        condition_id="cond_btc_up",
        question="Will BTC go above $68,000 in the next 15 minutes?",
        token_id_yes="token_yes",
        token_id_no="token_no",
        end_date="2026-03-09T12:00:00Z",
        active=True,
        fees_enabled=True,
        fee_rate_bps=200,
        tick_size=0.01,
        neg_risk=False,
        tags=["crypto", "btc"],
    )

    # Add orderbook for YES token
    state.update_orderbook(
        "token_yes",
        bids=[{"price": 0.50, "size": 100}],
        asks=[{"price": 0.52, "size": 100}],
    )

    return state, now_ms


def test_no_signal_without_rtds_data() -> None:
    state, _ = _setup_state()
    strategy = DivergenceStrategy()
    signal = strategy.evaluate(state)
    assert signal is None


def test_no_signal_small_move() -> None:
    state, now_ms = _setup_state()
    # Small BTC move (< min_move_pct default 0.3%)
    state.update_rtds("BTC", 67000.0, timestamp_ms=now_ms - 60_000)
    state.update_rtds("BTC", 67050.0, timestamp_ms=now_ms)  # +0.07%

    strategy = DivergenceStrategy()
    signal = strategy.evaluate(state)
    assert signal is None


def test_signal_on_significant_move() -> None:
    state, now_ms = _setup_state()
    # Significant BTC move (+0.5%)
    state.update_rtds("BTC", 67000.0, timestamp_ms=now_ms - 60_000)
    state.update_rtds("BTC", 67335.0, timestamp_ms=now_ms)  # +0.5%

    config = DivergenceConfig(min_move_pct=0.3, min_edge_bps=50)
    strategy = DivergenceStrategy(config=config)
    signal = strategy.evaluate(state)
    assert signal is not None
    assert signal.direction == "BUY_YES"  # BTC up → buy YES
    assert signal.edge_bps > 0
    assert signal.metadata["btc_momentum_pct"] > 0


def test_signal_on_down_move() -> None:
    state, now_ms = _setup_state()
    # Add a BTC Down market
    state.markets["cond_btc_down"] = MarketInfo(
        condition_id="cond_btc_down",
        question="Will BTC fall below $66,000 in the next 15 minutes?",
        token_id_yes="token_down_yes",
        token_id_no="token_down_no",
        end_date="2026-03-09T12:00:00Z",
        active=True,
        fees_enabled=True,
        fee_rate_bps=200,
        tick_size=0.01,
        neg_risk=False,
        tags=["crypto", "btc"],
    )
    state.update_orderbook(
        "token_down_yes",
        bids=[{"price": 0.30, "size": 100}],
        asks=[{"price": 0.32, "size": 100}],
    )

    # BTC drops -0.5%
    state.update_rtds("BTC", 67000.0, timestamp_ms=now_ms - 60_000)
    state.update_rtds("BTC", 66665.0, timestamp_ms=now_ms)  # -0.5%

    config = DivergenceConfig(min_move_pct=0.3, min_edge_bps=50)
    strategy = DivergenceStrategy(config=config)
    signal = strategy.evaluate(state)
    assert signal is not None
    assert signal.metadata["btc_momentum_pct"] < 0


def test_strategy_name() -> None:
    strategy = DivergenceStrategy()
    assert strategy.name == "divergence_rtds_clob"
