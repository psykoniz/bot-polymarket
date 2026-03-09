"""Abstract API client with International and US implementations.

Provides a common interface for orderbook, order management, fee rate,
and heartbeat operations across both Polymarket platforms.
"""

import abc
import logging
from dataclasses import dataclass
from typing import Any

import aiohttp

from polymarket_bot.config import BotConfig

logger = logging.getLogger("polymarket_bot")


@dataclass
class OrderRequest:
    """Order parameters for placement."""

    token_id: str
    side: str  # "BUY" or "SELL"
    price: float
    size: float
    order_type: str = "FOK"  # "FOK", "FAK", "GTC" (post-only)
    time_in_force: str = "FOK"


@dataclass
class OrderResponse:
    """Response from order placement."""

    order_id: str
    status: str  # "LIVE", "MATCHED", "REJECTED", "CANCELLED"
    filled_size: float = 0.0
    avg_fill_price: float = 0.0
    fee: float = 0.0
    raw: dict[str, Any] | None = None


class BaseApiClient(abc.ABC):
    """Abstract API client interface."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._session: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        """Initialize the HTTP session."""
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10)
        )

    async def stop(self) -> None:
        """Close the HTTP session."""
        if self._session:
            await self._session.close()
            self._session = None

    @abc.abstractmethod
    async def get_orderbook(self, token_id: str) -> dict[str, Any]:
        """Fetch L2 orderbook for a token."""

    @abc.abstractmethod
    async def place_order(self, order: OrderRequest) -> OrderResponse:
        """Place an order."""

    @abc.abstractmethod
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel a specific order."""

    @abc.abstractmethod
    async def cancel_all(self) -> int:
        """Cancel all open orders. Returns count of cancelled orders."""

    @abc.abstractmethod
    async def get_fee_rate(self) -> float:
        """Fetch current fee rate in basis points."""

    @abc.abstractmethod
    async def send_heartbeat(self) -> bool:
        """Send heartbeat to keep orders alive."""


class InternationalClient(BaseApiClient):
    """Polymarket International API client (polymarket.com).

    Wraps py-clob-client for authentication and order management.
    Falls back to direct REST calls where needed.
    """

    def __init__(self, config: BotConfig) -> None:
        super().__init__(config)
        self._clob_client: Any = None

    async def start(self) -> None:
        await super().start()
        try:
            from py_clob_client.client import ClobClient

            self._clob_client = ClobClient(
                self.config.platform.base_url,
                key=self.config.platform.private_key,
                chain_id=137,  # Polygon mainnet
            )
            # Derive API credentials
            self._clob_client.set_api_creds(
                self._clob_client.create_or_derive_api_creds()
            )
            logger.info("International CLOB client initialized")
        except ImportError:
            logger.warning("py-clob-client not installed, using REST fallback")
        except Exception:
            logger.exception("Failed to initialize CLOB client")

    async def get_orderbook(self, token_id: str) -> dict[str, Any]:
        if self._clob_client:
            try:
                book = self._clob_client.get_order_book(token_id)
                return {
                    "bids": [{"price": float(b.price), "size": float(b.size)} for b in book.bids],
                    "asks": [{"price": float(a.price), "size": float(a.size)} for a in book.asks],
                }
            except Exception:
                logger.exception(f"CLOB get_orderbook failed for {token_id}")

        # REST fallback
        url = f"{self.config.platform.base_url}/book"
        assert self._session is not None
        async with self._session.get(url, params={"token_id": token_id}) as resp:
            if resp.status == 200:
                return await resp.json()
            logger.error(f"GET /book returned {resp.status}")
            return {"bids": [], "asks": []}

    async def place_order(self, order: OrderRequest) -> OrderResponse:
        if self._clob_client:
            try:
                from py_clob_client.order_builder.constants import BUY, SELL

                side = BUY if order.side == "BUY" else SELL
                signed_order = self._clob_client.create_and_sign_order(
                    {
                        "token_id": order.token_id,
                        "price": order.price,
                        "size": order.size,
                        "side": side,
                    }
                )
                result = self._clob_client.post_order(signed_order, order.order_type)
                return OrderResponse(
                    order_id=result.get("orderID", result.get("id", "")),
                    status=result.get("status", "UNKNOWN"),
                    raw=result,
                )
            except Exception as e:
                logger.exception("CLOB place_order failed")
                return OrderResponse(order_id="", status=f"ERROR: {e}")

        return OrderResponse(order_id="", status="NO_CLIENT")

    async def cancel_order(self, order_id: str) -> bool:
        if self._clob_client:
            try:
                self._clob_client.cancel(order_id)
                return True
            except Exception:
                logger.exception(f"Cancel failed for {order_id}")
        return False

    async def cancel_all(self) -> int:
        if self._clob_client:
            try:
                result = self._clob_client.cancel_all()
                cancelled = result.get("canceled", []) if isinstance(result, dict) else []
                return len(cancelled)
            except Exception:
                logger.exception("Cancel all failed")
        return 0

    async def get_fee_rate(self) -> float:
        """Fetch fee rate — try CLOB client first, then REST."""
        if self._clob_client:
            try:
                rate = self._clob_client.get_fee_rate_bps()
                return float(rate)
            except Exception:
                pass

        # REST fallback
        url = f"{self.config.platform.base_url}/fee-rate"
        assert self._session is not None
        try:
            async with self._session.get(url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return float(data.get("fee_rate_bps", 200))
        except Exception:
            logger.warning("Failed to fetch fee rate, using default")
        return 200.0

    async def send_heartbeat(self) -> bool:
        url = f"{self.config.platform.base_url}/heartbeats"
        assert self._session is not None
        try:
            async with self._session.post(url) as resp:
                return resp.status == 200
        except Exception:
            logger.warning("Heartbeat failed")
            return False


class USClient(BaseApiClient):
    """Polymarket US API client (polymarketexchange.com).

    Placeholder — requires Ed25519 signed requests.
    To be completed when sandbox credentials are available.
    """

    async def start(self) -> None:
        await super().start()
        logger.info("US API client initialized (placeholder)")

    def _auth_headers(self, method: str, path: str, body: str = "") -> dict[str, str]:
        """Generate Ed25519 signed headers.

        TODO: Implement actual Ed25519 signing:
        1. Create timestamp
        2. Build signing payload: timestamp + method + path + body
        3. Sign with Ed25519 private key
        4. Return headers with X-API-Key, X-Timestamp, X-Signature
        """
        return {
            "X-API-Key": self.config.platform.us_api_key,
            "Content-Type": "application/json",
        }

    async def get_orderbook(self, token_id: str) -> dict[str, Any]:
        url = f"{self.config.platform.base_url}/v1/markets/{token_id}/book"
        headers = self._auth_headers("GET", f"/v1/markets/{token_id}/book")
        assert self._session is not None
        try:
            async with self._session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return {
                        "bids": [
                            {"price": float(b[0]), "size": float(b[1])}
                            for b in data.get("bids", [])
                        ],
                        "asks": [
                            {"price": float(a[0]), "size": float(a[1])}
                            for a in data.get("asks", [])
                        ],
                    }
                logger.error(f"US GET book returned {resp.status}")
        except Exception:
            logger.exception("US get_orderbook failed")
        return {"bids": [], "asks": []}

    async def place_order(self, order: OrderRequest) -> OrderResponse:
        url = f"{self.config.platform.base_url}/v1/orders"
        headers = self._auth_headers("POST", "/v1/orders")
        payload = {
            "instrument_id": order.token_id,
            "side": order.side.lower(),
            "type": "limit",
            "price": str(order.price),
            "qty": str(order.size),
            "time_in_force": order.time_in_force,
        }
        assert self._session is not None
        try:
            async with self._session.post(url, headers=headers, json=payload) as resp:
                data = await resp.json()
                return OrderResponse(
                    order_id=data.get("order_id", ""),
                    status=data.get("status", f"HTTP_{resp.status}"),
                    raw=data,
                )
        except Exception as e:
            logger.exception("US place_order failed")
            return OrderResponse(order_id="", status=f"ERROR: {e}")

    async def cancel_order(self, order_id: str) -> bool:
        url = f"{self.config.platform.base_url}/v1/orders/{order_id}"
        headers = self._auth_headers("DELETE", f"/v1/orders/{order_id}")
        assert self._session is not None
        try:
            async with self._session.delete(url, headers=headers) as resp:
                return resp.status in (200, 204)
        except Exception:
            logger.exception(f"US cancel failed for {order_id}")
            return False

    async def cancel_all(self) -> int:
        url = f"{self.config.platform.base_url}/v1/orders"
        headers = self._auth_headers("DELETE", "/v1/orders")
        assert self._session is not None
        try:
            async with self._session.delete(url, headers=headers) as resp:
                if resp.status in (200, 204):
                    data = await resp.json()
                    return data.get("cancelled_count", 0)
        except Exception:
            logger.exception("US cancel_all failed")
        return 0

    async def get_fee_rate(self) -> float:
        """US has flat 10 bps taker fee."""
        return 10.0

    async def send_heartbeat(self) -> bool:
        """US may not require heartbeats — placeholder."""
        return True


def create_api_client(config: BotConfig) -> BaseApiClient:
    """Factory: create the appropriate API client based on platform config.

    Args:
        config: Bot configuration.

    Returns:
        InternationalClient or USClient instance.
    """
    if config.platform.is_us:
        return USClient(config)
    return InternationalClient(config)
