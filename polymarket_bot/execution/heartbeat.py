"""Heartbeat loop for keeping orders alive.

Polymarket International auto-cancels orders if no heartbeat is received
for ~10 seconds. This module sends periodic heartbeats and triggers
the kill-switch on consecutive failures.
"""

import asyncio
import logging

from polymarket_bot.core.api_client import BaseApiClient
from polymarket_bot.data.state import BotState
from polymarket_bot.observability.logger import log_event
from polymarket_bot.observability.metrics import MetricsCollector
from polymarket_bot.utils.timestamps import epoch_ms

logger = logging.getLogger("polymarket_bot")

# Heartbeat interval — well under the ~10s auto-cancel threshold
HEARTBEAT_INTERVAL_S = 5.0
MAX_CONSECUTIVE_FAILURES = 3


class HeartbeatLoop:
    """Sends periodic heartbeats to the Polymarket API."""

    def __init__(
        self,
        api_client: BaseApiClient,
        state: BotState,
        metrics: MetricsCollector,
        interval_s: float = HEARTBEAT_INTERVAL_S,
    ) -> None:
        self._api = api_client
        self._state = state
        self._metrics = metrics
        self._interval = interval_s
        self._running = False
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """Start the heartbeat loop as a background task."""
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info(f"Heartbeat loop started (interval={self._interval}s)")

    async def stop(self) -> None:
        """Stop the heartbeat loop."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Heartbeat loop stopped")

    async def _loop(self) -> None:
        """Main heartbeat loop."""
        while self._running:
            try:
                success = await self._api.send_heartbeat()
                if success:
                    self._state.last_heartbeat_ms = epoch_ms()
                    self._state.consecutive_heartbeat_failures = 0
                else:
                    self._on_failure()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Heartbeat error")
                self._on_failure()

            await asyncio.sleep(self._interval)

    def _on_failure(self) -> None:
        """Handle a heartbeat failure."""
        self._state.consecutive_heartbeat_failures += 1
        self._metrics.record_heartbeat_failure()
        count = self._state.consecutive_heartbeat_failures

        log_event(logger, "heartbeat_failure", {
            "consecutive": count,
            "threshold": MAX_CONSECUTIVE_FAILURES,
        }, level="WARNING")

        if count >= MAX_CONSECUTIVE_FAILURES:
            self._state.activate_kill_switch(
                f"heartbeat_failure_{count}x"
            )
            log_event(logger, "kill_switch_heartbeat", {
                "consecutive_failures": count,
            }, level="ERROR")
