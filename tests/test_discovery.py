"""Tests for core/discovery.py."""

from polymarket_bot.core.discovery import filter_btc_fast_markets
from polymarket_bot.data.state import MarketInfo


def _make_market(question: str, tags: list[str] | None = None, active: bool = True) -> MarketInfo:
    return MarketInfo(
        condition_id=f"cond_{question[:10]}",
        question=question,
        token_id_yes="yes",
        token_id_no="no",
        end_date="2026-03-09",
        active=active,
        fees_enabled=True,
        fee_rate_bps=200,
        tick_size=0.01,
        neg_risk=False,
        tags=tags or [],
    )


def test_filter_btc_markets() -> None:
    markets = [
        _make_market("Will BTC go above $68k?", ["crypto", "btc"]),
        _make_market("Will ETH go above $4k?", ["crypto", "eth"]),
        _make_market("Bitcoin price over 70k?", ["crypto"]),
        _make_market("US Election winner?", ["politics"]),
    ]
    result = filter_btc_fast_markets(markets)
    assert len(result) == 2  # BTC and Bitcoin


def test_filter_excludes_inactive() -> None:
    markets = [
        _make_market("Will BTC go up?", ["btc"], active=False),
    ]
    result = filter_btc_fast_markets(markets)
    assert len(result) == 0
