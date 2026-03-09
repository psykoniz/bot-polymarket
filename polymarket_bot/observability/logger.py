"""Structured JSONL logging for the trading bot.

Every signal, decision, order, fill, and error is logged as a JSON line
with high-resolution timestamps for post-analysis.
"""

import json
import logging
import sys
from pathlib import Path
from typing import Any

from polymarket_bot.utils.timestamps import epoch_ms, iso_now


class JsonLineFormatter(logging.Formatter):
    """Format log records as single-line JSON."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": iso_now(),
            "epoch_ms": epoch_ms(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if hasattr(record, "data"):
            entry["data"] = record.data  # type: ignore[attr-defined]
        if record.exc_info and record.exc_info[1]:
            entry["exception"] = str(record.exc_info[1])
        return json.dumps(entry, default=str)


def setup_logger(
    name: str = "polymarket_bot",
    level: str = "INFO",
    log_file: str = "logs/bot.jsonl",
) -> logging.Logger:
    """Configure and return the structured logger.

    Args:
        name: Logger name.
        level: Log level string (DEBUG, INFO, WARNING, ERROR).
        log_file: Path to JSONL log file.

    Returns:
        Configured logger instance.
    """
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = JsonLineFormatter()

    # Console handler (stderr)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    logger.addHandler(console)

    # File handler
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def log_event(
    logger: logging.Logger,
    event: str,
    data: dict[str, Any] | None = None,
    level: str = "INFO",
) -> None:
    """Log a structured event with optional data payload.

    Args:
        logger: Logger instance.
        event: Event name/description.
        data: Optional key-value data to attach.
        level: Log level.
    """
    record = logger.makeRecord(
        name=logger.name,
        level=getattr(logging, level.upper(), logging.INFO),
        fn="",
        lno=0,
        msg=event,
        args=(),
        exc_info=None,
    )
    if data:
        record.data = data  # type: ignore[attr-defined]
    logger.handle(record)
