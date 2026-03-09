"""Tests for core/risk_engine.py."""

from polymarket_bot.config import RiskConfig
from polymarket_bot.core.risk_engine import RiskEngine
from polymarket_bot.data.state import BotState
from polymarket_bot.observability.metrics import MetricsCollector


def _make_engine() -> tuple[RiskEngine, BotState]:
    config = RiskConfig(
        max_position_size=100.0,
        max_daily_loss=50.0,
        max_consecutive_failures=3,
        kill_switch_drawdown_pct=10.0,
    )
    return RiskEngine(config=config), BotState()


def test_order_passes_when_within_limits() -> None:
    engine, state = _make_engine()
    check = engine.check_order(state, size=10, price=0.50)
    assert check.passed


def test_order_rejected_on_kill_switch() -> None:
    engine, state = _make_engine()
    state.activate_kill_switch("test")
    check = engine.check_order(state, size=1, price=0.01)
    assert not check.passed
    assert "kill_switch" in check.reason


def test_order_rejected_on_exposure_limit() -> None:
    engine, state = _make_engine()
    # Exceed max_position_size of 100
    check = engine.check_order(state, size=300, price=0.50)
    assert not check.passed
    assert "exposure_limit" in check.reason


def test_consecutive_failures_trigger_kill_switch() -> None:
    engine, state = _make_engine()
    for _ in range(3):
        engine.record_failure(state)
    assert state.kill_switch_active
    assert "consecutive_failures" in state.kill_switch_reason


def test_daily_loss_blocks_orders() -> None:
    engine, state = _make_engine()
    # Record losses exceeding max_daily_loss
    engine.record_fill(-60.0)
    check = engine.check_order(state, size=1, price=0.50)
    assert not check.passed
    assert "daily_loss" in check.reason


def test_reset_daily() -> None:
    engine, state = _make_engine()
    engine.record_fill(-30.0)
    engine.record_failure(state)
    engine.reset_daily()
    assert engine.daily_pnl == 0.0
    assert engine.consecutive_failures == 0
