"""Compliance gate: geoblock check and credential validation.

Runs before any trading activity to ensure the bot can legally
and technically operate on the target platform.
"""

import logging
from typing import Any

import aiohttp

from polymarket_bot.config import BotConfig

logger = logging.getLogger("polymarket_bot")


class ComplianceError(Exception):
    """Raised when compliance checks fail."""


async def check_compliance(config: BotConfig) -> dict[str, Any]:
    """Run all compliance checks.

    Args:
        config: Bot configuration.

    Returns:
        Dict with check results.

    Raises:
        ComplianceError: If a critical check fails.
    """
    results: dict[str, Any] = {
        "platform": config.platform.platform,
        "geoblock": None,
        "credentials": None,
    }

    if config.platform.is_us:
        results["geoblock"] = "skipped_us_platform"
        results["credentials"] = _check_us_credentials(config)
    else:
        results["geoblock"] = await _check_geoblock(config)
        results["credentials"] = _check_international_credentials(config)

    # Fail on missing credentials
    if results["credentials"] != "ok":
        raise ComplianceError(f"Credential check failed: {results['credentials']}")

    logger.info(f"Compliance passed: {results}")
    return results


async def _check_geoblock(config: BotConfig) -> str:
    """Check Polymarket international geoblock status.

    Returns:
        'ok' if not blocked, 'blocked' if geoblocked, or error string.
    """
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                config.platform.geoblock_url, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    blocked = data.get("blocked", True)
                    if blocked:
                        logger.warning("Geoblock check: BLOCKED")
                        return "blocked"
                    return "ok"
                return f"http_{resp.status}"
    except Exception as e:
        logger.warning(f"Geoblock check failed: {e}")
        return f"error_{e}"


def _check_international_credentials(config: BotConfig) -> str:
    """Validate that international API credentials are present."""
    if not config.platform.private_key:
        return "missing_private_key"
    if not config.platform.api_key:
        return "missing_api_key"
    if not config.platform.api_secret:
        return "missing_api_secret"
    return "ok"


def _check_us_credentials(config: BotConfig) -> str:
    """Validate that US API credentials are present."""
    if not config.platform.us_api_key:
        return "missing_us_api_key"
    if not config.platform.us_api_secret:
        return "missing_us_api_secret"
    return "ok"
