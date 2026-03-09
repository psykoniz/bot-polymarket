"""High-resolution timing utilities.

Provides monotonic microsecond timestamps for latency measurement
and epoch millisecond timestamps for log correlation.
"""

import time


def monotonic_us() -> int:
    """Return monotonic clock value in microseconds."""
    return int(time.monotonic_ns() // 1_000)


def epoch_ms() -> int:
    """Return current epoch time in milliseconds."""
    return int(time.time() * 1_000)


def epoch_us() -> int:
    """Return current epoch time in microseconds."""
    return int(time.time() * 1_000_000)


def latency_us(start_monotonic_us: int) -> int:
    """Compute elapsed microseconds since a monotonic start."""
    return monotonic_us() - start_monotonic_us


def iso_now() -> str:
    """Return current UTC time as ISO 8601 string."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
