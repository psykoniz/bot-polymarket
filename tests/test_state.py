"""Tests for data/state.py."""

import time

from polymarket_bot.data.state import BotState, OrderBook, OrderBookLevel


def test_update_orderbook() -> None:
    state = BotState()
    state.update_orderbook(
        "token_abc",
        bids=[{"price": 0.55, "size": 100}],
        asks=[{"price": 0.57, "size": 50}],
    )
    book = state.orderbooks["token_abc"]
    assert book.best_bid == 0.55
    assert book.best_ask == 0.57
    assert book.midpoint is not None
    assert abs(book.midpoint - 0.56) < 0.001
    assert book.spread is not None
    assert abs(book.spread - 0.02) < 0.001


def test_update_rtds() -> None:
    state = BotState()
    state.update_rtds("BTC", 67000.0, timestamp_ms=1000)
    state.update_rtds("BTC", 67100.0, timestamp_ms=2000)

    latest = state.get_latest_rtds("BTC")
    assert latest is not None
    assert latest.price == 67100.0
    assert latest.timestamp_ms == 2000


def test_rtds_window() -> None:
    state = BotState()
    now_ms = int(time.time() * 1000)

    state.update_rtds("BTC", 67000.0, timestamp_ms=now_ms - 5000)
    state.update_rtds("BTC", 67100.0, timestamp_ms=now_ms - 1000)
    state.update_rtds("BTC", 67200.0, timestamp_ms=now_ms)

    window = state.get_rtds_window("BTC", 3000)
    assert len(window) == 2  # last 3 seconds

    all_prices = state.get_rtds_window("BTC", 10000)
    assert len(all_prices) == 3


def test_kill_switch() -> None:
    state = BotState()
    assert not state.kill_switch_active

    state.activate_kill_switch("test_reason")
    assert state.kill_switch_active
    assert state.kill_switch_reason == "test_reason"


def test_total_exposure() -> None:
    state = BotState()
    assert state.get_total_exposure() == 0.0


def test_orderbook_no_data() -> None:
    book = OrderBook(token_id="empty")
    assert book.best_bid is None
    assert book.best_ask is None
    assert book.midpoint is None
    assert book.spread is None
