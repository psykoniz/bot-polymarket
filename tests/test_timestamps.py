"""Tests for utils/timestamps.py."""

import time

from polymarket_bot.utils.timestamps import (
    epoch_ms,
    epoch_us,
    iso_now,
    latency_us,
    monotonic_us,
)


def test_monotonic_us_is_increasing() -> None:
    a = monotonic_us()
    b = monotonic_us()
    assert b >= a


def test_epoch_ms_reasonable() -> None:
    ms = epoch_ms()
    # Should be after 2024-01-01
    assert ms > 1_704_067_200_000


def test_epoch_us_reasonable() -> None:
    us = epoch_us()
    assert us > 1_704_067_200_000_000


def test_latency_us_non_negative() -> None:
    start = monotonic_us()
    time.sleep(0.001)
    elapsed = latency_us(start)
    assert elapsed >= 0


def test_iso_now_format() -> None:
    ts = iso_now()
    assert "T" in ts
    assert "+" in ts or "Z" in ts or ts.endswith("+00:00")
