"""Tests for data/ws_handlers.py."""

import asyncio

from polymarket_bot.data.state import BotState
from polymarket_bot.data.ws_handlers import (
    handle_market_message,
    handle_rtds_message,
    handle_user_message,
)
from polymarket_bot.observability.metrics import MetricsCollector
from polymarket_bot.utils.timestamps import epoch_ms


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def test_handle_market_international_format() -> None:
    state = BotState()
    metrics = MetricsCollector()

    msg = {
        "asset_id": "token_abc",
        "event_type": "book",
        "bids": [{"price": "0.55", "size": "100"}],
        "asks": [{"price": "0.57", "size": "50"}],
        "timestamp": str(epoch_ms()),
        "_recv_ms": epoch_ms(),
    }

    _run(handle_market_message(msg, state, metrics))
    assert "token_abc" in state.orderbooks
    assert state.orderbooks["token_abc"].best_bid == 0.55
    assert state.orderbooks["token_abc"].best_ask == 0.57


def test_handle_market_us_format() -> None:
    state = BotState()
    metrics = MetricsCollector()

    msg = {
        "type": "book",
        "instrument_id": "instr_123",
        "bids": [["0.60", "200"]],
        "asks": [["0.62", "150"]],
        "_recv_ms": epoch_ms(),
    }

    _run(handle_market_message(msg, state, metrics))
    assert "instr_123" in state.orderbooks
    assert state.orderbooks["instr_123"].best_bid == 0.60


def test_handle_rtds_batch() -> None:
    state = BotState()
    metrics = MetricsCollector()

    msg = {
        "type": "crypto_prices",
        "data": {"BTC": 67500.12, "ETH": 3420.55},
        "timestamp": epoch_ms(),
        "_recv_ms": epoch_ms(),
    }

    _run(handle_rtds_message(msg, state, metrics))
    btc = state.get_latest_rtds("BTC")
    eth = state.get_latest_rtds("ETH")
    assert btc is not None and btc.price == 67500.12
    assert eth is not None and eth.price == 3420.55


def test_handle_rtds_single() -> None:
    state = BotState()
    metrics = MetricsCollector()

    msg = {
        "symbol": "BTC",
        "price": 68000.0,
        "timestamp": epoch_ms(),
        "_recv_ms": epoch_ms(),
    }

    _run(handle_rtds_message(msg, state, metrics))
    btc = state.get_latest_rtds("BTC")
    assert btc is not None and btc.price == 68000.0


def test_handle_rtds_ping_ignored() -> None:
    state = BotState()
    metrics = MetricsCollector()
    msg = {"type": "ping", "_recv_ms": epoch_ms()}
    _run(handle_rtds_message(msg, state, metrics))
    assert not state.rtds_prices


def test_handle_user_fill() -> None:
    state = BotState()
    metrics = MetricsCollector()

    msg = {
        "event": "MATCHED",
        "order": {
            "id": "order_123",
            "market": "market_abc",
            "side": "BUY",
            "asset_id": "token_xyz",
            "price": "0.55",
            "original_size": "10",
            "fee": "0.05",
            "match_price": "0.55",
        },
        "_recv_ms": epoch_ms(),
    }

    _run(handle_user_message(msg, state, metrics))
    assert metrics.total_trades == 1
    assert metrics.trades[0].filled
