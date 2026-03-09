"""WebSocket connection manager with auto-reconnect.

Manages connections to Polymarket's three WS channels:
- Market: orderbook updates
- User: order lifecycle events
- RTDS: crypto price feed
"""

import asyncio
import logging
from typing import Any, Callable, Coroutine

import websockets
from websockets.asyncio.client import ClientConnection

from polymarket_bot.utils.timestamps import epoch_ms

logger = logging.getLogger("polymarket_bot")

# Type alias for message handler callbacks
MessageHandler = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class WSConnection:
    """Single WebSocket connection with auto-reconnect and backoff."""

    def __init__(
        self,
        name: str,
        url: str,
        on_message: MessageHandler,
        subscribe_msg: dict[str, Any] | list[dict[str, Any]] | None = None,
        ping_interval_s: float = 10.0,
        max_reconnect_delay_s: float = 60.0,
    ) -> None:
        self.name = name
        self.url = url
        self.on_message = on_message
        self.subscribe_msg = subscribe_msg
        self.ping_interval_s = ping_interval_s
        self.max_reconnect_delay_s = max_reconnect_delay_s

        self._ws: ClientConnection | None = None
        self._running = False
        self._reconnect_delay = 1.0
        self._task: asyncio.Task[None] | None = None

    @property
    def connected(self) -> bool:
        return self._ws is not None and self._ws.open

    async def start(self) -> None:
        """Start the connection loop as a background task."""
        self._running = True
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Gracefully stop the connection."""
        self._running = False
        if self._ws:
            await self._ws.close()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run_loop(self) -> None:
        """Main loop: connect, subscribe, read messages, reconnect on failure."""
        while self._running:
            try:
                async with websockets.connect(
                    self.url,
                    ping_interval=self.ping_interval_s,
                    ping_timeout=self.ping_interval_s * 2,
                ) as ws:
                    self._ws = ws
                    self._reconnect_delay = 1.0
                    logger.info(f"WS {self.name} connected to {self.url}")

                    # Send subscription messages
                    await self._subscribe(ws)

                    # Read loop
                    async for raw_message in ws:
                        if not self._running:
                            break
                        try:
                            import json

                            msg = json.loads(raw_message)
                            msg["_recv_ms"] = epoch_ms()
                            await self.on_message(msg)
                        except Exception:
                            logger.exception(f"WS {self.name} handler error")

            except asyncio.CancelledError:
                break
            except Exception:
                logger.warning(
                    f"WS {self.name} disconnected, reconnecting in {self._reconnect_delay}s"
                )
                await asyncio.sleep(self._reconnect_delay)
                self._reconnect_delay = min(
                    self._reconnect_delay * 2, self.max_reconnect_delay_s
                )

        self._ws = None
        logger.info(f"WS {self.name} stopped")

    async def _subscribe(self, ws: ClientConnection) -> None:
        """Send subscription messages after connecting."""
        if self.subscribe_msg is None:
            return
        import json

        msgs = (
            self.subscribe_msg
            if isinstance(self.subscribe_msg, list)
            else [self.subscribe_msg]
        )
        for msg in msgs:
            await ws.send(json.dumps(msg))
            logger.info(f"WS {self.name} subscribed: {msg}")


class WSManager:
    """Manages all three WebSocket connections."""

    def __init__(self) -> None:
        self.connections: dict[str, WSConnection] = {}

    def add(self, conn: WSConnection) -> None:
        """Register a named connection."""
        self.connections[conn.name] = conn

    async def start_all(self) -> None:
        """Start all registered connections."""
        for conn in self.connections.values():
            await conn.start()

    async def stop_all(self) -> None:
        """Stop all registered connections."""
        for conn in self.connections.values():
            await conn.stop()

    def is_connected(self, name: str) -> bool:
        """Check if a named connection is alive."""
        conn = self.connections.get(name)
        return conn.connected if conn else False
