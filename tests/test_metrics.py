"""Tests for observability/metrics.py."""

from polymarket_bot.observability.metrics import MetricsCollector, SignalRecord, TradeRecord
from polymarket_bot.utils.timestamps import epoch_ms


def test_empty_metrics() -> None:
    m = MetricsCollector()
    snap = m.snapshot()
    assert snap["total_signals"] == 0
    assert snap["total_trades"] == 0
    assert snap["fill_rate"] == 0.0
    assert snap["total_pnl"] == 0.0


def test_record_trade() -> None:
    m = MetricsCollector()
    trade = TradeRecord(
        timestamp_ms=epoch_ms(),
        market_id="market1",
        side="BUY",
        token_id="token1",
        price=0.50,
        size=10,
        fee=0.05,
        mode="dry-run",
        filled=True,
        fill_price=0.50,
        pnl=1.5,
    )
    m.record_trade(trade)
    assert m.total_trades == 1
    assert m.filled_trades == 1
    assert m.fill_rate == 1.0
    assert m.total_pnl == 1.5
    assert m.total_fees == 0.05


def test_record_signal() -> None:
    m = MetricsCollector()
    sig = SignalRecord(
        timestamp_ms=epoch_ms(),
        strategy="divergence",
        market_id="m1",
        direction="BUY_YES",
        edge_bps=150,
        total_cost_bps=80,
        passed_cost_gate=True,
        passed_risk_gate=True,
        executed=True,
    )
    m.record_signal(sig)
    assert m.total_signals == 1
    assert m.signals_passed_cost_gate == 1
    assert m.signals_executed == 1


def test_ws_latency() -> None:
    m = MetricsCollector()
    m.record_ws_latency(100)
    m.record_ws_latency(200)
    assert m.avg_ws_latency_us == 150.0
