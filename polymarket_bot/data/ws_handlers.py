"""WebSocket message parsers for Polymarket channels.

Handles three message types:
- Market channel: orderbook snapshots and updates
- User channel: order lifecycle (MATCHED → MINED → CONFIRMED)
- RTDS channel: crypto price updates (Binance/Chainlink)
"""

import logging
from typing import Any

from polymarket_bot.data.state import BotState
from polymarket_bot.observability.metrics import MetricsCollector, TradeRecord
from polymarket_bot.utils.timestamps import epoch_ms

logger = logging.getLogger("polymarket_bot")


async def handle_market_message(
    msg: dict[str, Any],
    state: BotState,
    metrics: MetricsCollector,
) -> None:
    """Parse and apply a market channel message (orderbook).

    International format:
        [{"event_type": "book", "asset_id": "...",
          "market": "...", "timestamp": "...",
          "bids": [{"price": "0.55", "size": "100"}],
          "asks": [{"price": "0.56", "size": "50"}]}]

    US format:
        {"type": "book", "instrument_id": "...",
         "bids": [["0.55", "100"]], "asks": [["0.56", "50"]]}
    """
    recv_ms = msg.get("_recv_ms", epoch_ms())

    # International format: list of events
    if isinstance(msg, list) or (isinstance(msg, dict) and isinstance(msg.get("data"), list)):
        events = msg if isinstance(msg, list) else msg.get("data", [])
        for event in events:
            if event.get("event_type") == "book":
                _apply_book_international(event, state)
    # US format: single message
    elif msg.get("type") == "book":
        _apply_book_us(msg, state)
    # Wrapped in data array (common Polymarket pattern)
    elif "asset_id" in msg and ("bids" in msg or "asks" in msg):
        _apply_book_international(msg, state)

    latency_us = (epoch_ms() - recv_ms) * 1000
    if latency_us > 0:
        metrics.record_ws_latency(int(latency_us))


def _apply_book_international(event: dict[str, Any], state: BotState) -> None:
    """Apply an international-format orderbook update."""
    token_id = event.get("asset_id", "")
    if not token_id:
        return

    bids = [
        {"price": float(b["price"]), "size": float(b["size"])}
        for b in event.get("bids", [])
    ]
    asks = [
        {"price": float(a["price"]), "size": float(a["size"])}
        for a in event.get("asks", [])
    ]

    ts = int(event.get("timestamp", epoch_ms()))
    state.update_orderbook(token_id, bids, asks, timestamp_ms=ts)
    logger.debug(f"Orderbook updated: {token_id}, {len(bids)} bids, {len(asks)} asks")


def _apply_book_us(msg: dict[str, Any], state: BotState) -> None:
    """Apply a US-format orderbook update."""
    token_id = msg.get("instrument_id", "")
    if not token_id:
        return

    bids = [
        {"price": float(b[0]), "size": float(b[1])}
        for b in msg.get("bids", [])
    ]
    asks = [
        {"price": float(a[0]), "size": float(a[1])}
        for a in msg.get("asks", [])
    ]

    state.update_orderbook(token_id, bids, asks)
    logger.debug(f"Orderbook updated (US): {token_id}")


async def handle_user_message(
    msg: dict[str, Any],
    state: BotState,
    metrics: MetricsCollector,
) -> None:
    """Parse and apply a user channel message (order lifecycle).

    International format:
        {"type": "order", "event": "MATCHED"|"MINED"|"CONFIRMED",
         "order": {...}, "timestamp": "..."}

    US format:
        {"type": "order_update", "status": "FILLED"|"PARTIAL",
         "order_id": "...", "filled_qty": ..., "avg_price": ...}
    """
    event_type = msg.get("event") or msg.get("type", "")

    if event_type in ("MATCHED", "FILLED", "order_fill"):
        order_data = msg.get("order", msg)
        logger.info(f"Order filled: {order_data.get('id', 'unknown')}")

        # Record as trade
        trade = TradeRecord(
            timestamp_ms=epoch_ms(),
            market_id=order_data.get("market", order_data.get("instrument_id", "")),
            side=order_data.get("side", ""),
            token_id=order_data.get("asset_id", order_data.get("instrument_id", "")),
            price=float(order_data.get("price", 0)),
            size=float(order_data.get("original_size", order_data.get("qty", 0))),
            fee=float(order_data.get("fee", 0)),
            mode="live",
            filled=True,
            fill_price=float(order_data.get("match_price", order_data.get("avg_price", 0))),
        )
        metrics.record_trade(trade)

    elif event_type in ("CONFIRMED", "MINED"):
        logger.debug(f"Order {event_type}: {msg.get('order', {}).get('id', 'unknown')}")

    elif event_type in ("CANCELLED", "REJECTED"):
        logger.warning(f"Order {event_type}: {msg}")


async def handle_rtds_message(
    msg: dict[str, Any],
    state: BotState,
    metrics: MetricsCollector,
) -> None:
    """Parse and apply an RTDS crypto price message.

    Expected format:
        {"type": "crypto_prices", "data": {"BTC": 67500.12, "ETH": 3420.55},
         "timestamp": 1710000000000}

    Or individual price update:
        {"symbol": "BTC", "price": 67500.12, "timestamp": 1710000000000}
    """
    recv_ms = msg.get("_recv_ms", epoch_ms())

    if "data" in msg and isinstance(msg["data"], dict):
        # Batch format
        ts = msg.get("timestamp", epoch_ms())
        for symbol, price in msg["data"].items():
            state.update_rtds(symbol, float(price), timestamp_ms=int(ts))
    elif "symbol" in msg and "price" in msg:
        # Single format
        ts = msg.get("timestamp", epoch_ms())
        state.update_rtds(msg["symbol"], float(msg["price"]), timestamp_ms=int(ts))
    elif msg.get("type") == "ping":
        # RTDS sends PING every 5s — ignore
        return
    else:
        logger.debug(f"RTDS unknown message format: {msg}")
        return

    latency_us = (epoch_ms() - recv_ms) * 1000
    if latency_us > 0:
        metrics.record_ws_latency(int(latency_us))
