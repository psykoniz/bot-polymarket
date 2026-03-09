"""Market discovery via Gamma API (international) or REST API (US).

Finds and filters active BTC fast markets suitable for the divergence strategy.
Populates BotState.markets with MarketInfo entries.
"""

import logging
from typing import Any

import aiohttp

from polymarket_bot.config import BotConfig
from polymarket_bot.data.state import BotState, MarketInfo

logger = logging.getLogger("polymarket_bot")

# Gamma API defaults
GAMMA_MARKETS_ENDPOINT = "/markets"
GAMMA_DEFAULT_PARAMS = {
    "active": "true",
    "closed": "false",
    "limit": "100",
}


async def discover_markets(
    config: BotConfig,
    state: BotState,
    tags: list[str] | None = None,
    query: str | None = None,
) -> list[MarketInfo]:
    """Discover active markets and populate state.

    Args:
        config: Bot configuration.
        state: Bot state to populate.
        tags: Optional tag filters (e.g. ["crypto", "btc"]).
        query: Optional text query filter.

    Returns:
        List of discovered MarketInfo objects.
    """
    if config.platform.is_us:
        return await _discover_us(config, state, query)
    return await _discover_international(config, state, tags, query)


async def _discover_international(
    config: BotConfig,
    state: BotState,
    tags: list[str] | None = None,
    query: str | None = None,
) -> list[MarketInfo]:
    """Discover markets via Gamma API (international).

    GET https://gamma-api.polymarket.com/markets
    Params: active, closed, limit, tag, slug (for text search)
    """
    url = f"{config.platform.gamma_url}{GAMMA_MARKETS_ENDPOINT}"
    params = dict(GAMMA_DEFAULT_PARAMS)

    if tags:
        params["tag"] = ",".join(tags)
    if query:
        params["slug"] = query

    markets: list[MarketInfo] = []

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url, params=params, timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status != 200:
                    logger.error(f"Gamma API returned {resp.status}")
                    return markets

                data = await resp.json()
                raw_markets = data if isinstance(data, list) else data.get("data", [])

                for raw in raw_markets:
                    market = _parse_gamma_market(raw)
                    if market:
                        markets.append(market)
                        state.markets[market.condition_id] = market

    except Exception:
        logger.exception("Market discovery failed (international)")

    logger.info(f"Discovered {len(markets)} markets (international)")
    return markets


async def _discover_us(
    config: BotConfig,
    state: BotState,
    query: str | None = None,
) -> list[MarketInfo]:
    """Discover markets via US REST API.

    Placeholder — requires Ed25519 signed requests.
    Will query GET /v1/markets with auth headers.
    """
    url = f"{config.platform.base_url}/v1/markets"
    markets: list[MarketInfo] = []

    try:
        async with aiohttp.ClientSession() as session:
            headers = _us_auth_headers(config, "GET", "/v1/markets")
            params: dict[str, str] = {}
            if query:
                params["query"] = query

            async with session.get(
                url, headers=headers, params=params, timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status != 200:
                    logger.error(f"US Markets API returned {resp.status}")
                    return markets

                data = await resp.json()
                raw_markets = data if isinstance(data, list) else data.get("markets", [])

                for raw in raw_markets:
                    market = _parse_us_market(raw)
                    if market:
                        markets.append(market)
                        state.markets[market.condition_id] = market

    except Exception:
        logger.exception("Market discovery failed (US)")

    logger.info(f"Discovered {len(markets)} markets (US)")
    return markets


def _parse_gamma_market(raw: dict[str, Any]) -> MarketInfo | None:
    """Parse a Gamma API market response into MarketInfo."""
    try:
        condition_id = raw.get("condition_id", raw.get("conditionId", ""))
        if not condition_id:
            return None

        # Extract token IDs from tokens array
        tokens = raw.get("tokens", [])
        token_yes = ""
        token_no = ""
        for token in tokens:
            outcome = token.get("outcome", "").upper()
            if outcome == "YES":
                token_yes = token.get("token_id", "")
            elif outcome == "NO":
                token_no = token.get("token_id", "")

        # If tokens not in expected format, try clobTokenIds
        if not token_yes:
            clob_ids = raw.get("clobTokenIds", raw.get("clob_token_ids", ""))
            if isinstance(clob_ids, str) and clob_ids:
                parts = clob_ids.strip("[]").split(",")
                if len(parts) >= 1:
                    token_yes = parts[0].strip().strip('"')
                if len(parts) >= 2:
                    token_no = parts[1].strip().strip('"')

        return MarketInfo(
            condition_id=condition_id,
            question=raw.get("question", ""),
            token_id_yes=token_yes,
            token_id_no=token_no,
            end_date=raw.get("end_date_iso", raw.get("endDate", "")),
            active=raw.get("active", False),
            fees_enabled=raw.get("fees_enabled", raw.get("enableOrderBook", False)),
            fee_rate_bps=float(raw.get("fee_rate_bps", raw.get("feeRateBps", 0))),
            tick_size=float(raw.get("minimum_tick_size", raw.get("tickSize", 0.01))),
            neg_risk=raw.get("neg_risk", raw.get("negRisk", False)),
            tags=raw.get("tags", []),
            min_tick_size=float(raw.get("minimum_tick_size", raw.get("tickSize", 0.01))),
            extra={
                "slug": raw.get("slug", ""),
                "volume": raw.get("volume", 0),
                "liquidity": raw.get("liquidity", 0),
            },
        )
    except Exception:
        logger.debug(f"Failed to parse market: {raw.get('condition_id', 'unknown')}")
        return None


def _parse_us_market(raw: dict[str, Any]) -> MarketInfo | None:
    """Parse a US API market response into MarketInfo."""
    try:
        market_id = raw.get("id", raw.get("market_id", ""))
        if not market_id:
            return None

        return MarketInfo(
            condition_id=market_id,
            question=raw.get("title", raw.get("question", "")),
            token_id_yes=raw.get("yes_instrument_id", ""),
            token_id_no=raw.get("no_instrument_id", ""),
            end_date=raw.get("expiration", raw.get("end_date", "")),
            active=raw.get("status", "") == "ACTIVE",
            fees_enabled=True,  # US always has fees
            fee_rate_bps=10.0,  # US flat 10 bps
            tick_size=float(raw.get("tick_size", 0.01)),
            neg_risk=False,
            tags=raw.get("categories", []),
            extra={"volume": raw.get("volume", 0)},
        )
    except Exception:
        logger.debug(f"Failed to parse US market: {raw.get('id', 'unknown')}")
        return None


def _us_auth_headers(config: BotConfig, method: str, path: str) -> dict[str, str]:
    """Generate Ed25519 signed headers for US API.

    Placeholder — actual signing requires the Ed25519 private key
    and specific header format from Polymarket US docs.
    """
    # TODO: Implement Ed25519 signing when US sandbox credentials are available
    return {
        "X-API-Key": config.platform.us_api_key,
        "Content-Type": "application/json",
    }


def filter_btc_fast_markets(markets: list[MarketInfo]) -> list[MarketInfo]:
    """Filter markets to BTC-related fast markets (5-15 min expiry).

    Args:
        markets: List of discovered markets.

    Returns:
        Filtered list of BTC fast markets.
    """
    btc_keywords = {"btc", "bitcoin", "btc/usd", "btcusd"}
    result = []
    for m in markets:
        question_lower = m.question.lower()
        tags_lower = {t.lower() for t in m.tags}

        is_btc = any(kw in question_lower for kw in btc_keywords) or bool(
            btc_keywords & tags_lower
        )
        if is_btc and m.active:
            result.append(m)

    logger.info(f"Filtered to {len(result)} BTC fast markets")
    return result
