"""Tests for core/cost_model.py."""

from polymarket_bot.core.cost_model import CostEstimate, CostModel


def test_us_taker_fee() -> None:
    model = CostModel(platform="us", safety_margin_bps=50)
    cost = model.estimate(
        price=0.50,
        size=10,
        side="BUY",
        best_bid=0.49,
        best_ask=0.51,
        execution_style="taker",
    )
    assert cost.fee_bps == 10.0
    assert cost.maker_rebate_bps == 0.0
    assert cost.spread_bps > 0
    assert cost.total_bps > 0


def test_us_maker_rebate() -> None:
    model = CostModel(platform="us", safety_margin_bps=50)
    cost = model.estimate(
        price=0.50,
        size=10,
        side="BUY",
        best_bid=0.49,
        best_ask=0.51,
        execution_style="maker",
    )
    assert cost.fee_bps == 0.0
    assert cost.maker_rebate_bps == 10.0
    assert cost.net_cost_bps < cost.total_bps


def test_international_fee_curve() -> None:
    model = CostModel(platform="international", safety_margin_bps=50)
    cost_mid = model.estimate(
        price=0.50,
        size=10,
        side="BUY",
        best_bid=0.49,
        best_ask=0.51,
        execution_style="taker",
    )
    cost_extreme = model.estimate(
        price=0.95,
        size=10,
        side="BUY",
        best_bid=0.94,
        best_ask=0.96,
        execution_style="taker",
    )
    # Fee at 0.50 should be higher than at 0.95 (bell curve)
    assert cost_mid.fee_bps > cost_extreme.fee_bps


def test_is_profitable() -> None:
    model = CostModel(platform="us", safety_margin_bps=50)
    cost = CostEstimate(fee_bps=10, spread_bps=20, slippage_bps=5, total_bps=35)

    # Edge exceeds cost + safety margin (50)
    assert model.is_profitable(edge_bps=100, cost=cost)
    # Edge does not exceed
    assert not model.is_profitable(edge_bps=50, cost=cost)


def test_default_spread_no_orderbook() -> None:
    model = CostModel(platform="us", safety_margin_bps=50)
    cost = model.estimate(
        price=0.50,
        size=10,
        side="BUY",
        best_bid=None,
        best_ask=None,
        execution_style="taker",
    )
    assert cost.spread_bps == 50.0  # default
