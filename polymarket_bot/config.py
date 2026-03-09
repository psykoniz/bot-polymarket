"""Configuration loaded from environment variables via .env file."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class PlatformConfig:
    """Polymarket platform credentials and endpoints."""

    platform: str = field(default_factory=lambda: os.getenv("POLY_PLATFORM", "international"))

    # International (polymarket.com)
    api_key: str = field(default_factory=lambda: os.getenv("POLY_API_KEY", ""))
    api_secret: str = field(default_factory=lambda: os.getenv("POLY_API_SECRET", ""))
    api_passphrase: str = field(default_factory=lambda: os.getenv("POLY_API_PASSPHRASE", ""))
    private_key: str = field(default_factory=lambda: os.getenv("POLY_PRIVATE_KEY", ""))

    # US (polymarketexchange.com)
    us_api_key: str = field(default_factory=lambda: os.getenv("POLY_US_API_KEY", ""))
    us_api_secret: str = field(default_factory=lambda: os.getenv("POLY_US_API_SECRET", ""))

    @property
    def is_us(self) -> bool:
        return self.platform == "us"

    @property
    def base_url(self) -> str:
        if self.is_us:
            return "https://api.polymarketexchange.com"
        return "https://clob.polymarket.com"

    @property
    def gamma_url(self) -> str:
        return "https://gamma-api.polymarket.com"

    @property
    def ws_market_url(self) -> str:
        if self.is_us:
            return "wss://api.polymarketexchange.com/v1/ws/markets"
        return "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    @property
    def ws_user_url(self) -> str:
        if self.is_us:
            return "wss://api.polymarketexchange.com/v1/ws/private"
        return "wss://ws-subscriptions-clob.polymarket.com/ws/user"

    @property
    def ws_rtds_url(self) -> str:
        return "wss://ws-live-data.polymarket.com"

    @property
    def geoblock_url(self) -> str:
        return "https://polymarket.com/api/geoblock"


@dataclass(frozen=True)
class TradingConfig:
    """Trading mode and execution parameters."""

    mode: str = field(default_factory=lambda: os.getenv("TRADING_MODE", "dry-run"))

    @property
    def is_dry_run(self) -> bool:
        return self.mode == "dry-run"

    @property
    def is_live(self) -> bool:
        return self.mode.startswith("live-")

    @property
    def execution_style(self) -> str:
        """Return 'taker', 'maker', 'dual', or 'dry-run'."""
        if self.is_dry_run:
            return "dry-run"
        return self.mode.removeprefix("live-")


@dataclass(frozen=True)
class RiskConfig:
    """Risk management parameters."""

    max_position_size: float = field(
        default_factory=lambda: float(os.getenv("MAX_POSITION_SIZE", "50.0"))
    )
    max_daily_loss: float = field(
        default_factory=lambda: float(os.getenv("MAX_DAILY_LOSS", "25.0"))
    )
    max_consecutive_failures: int = field(
        default_factory=lambda: int(os.getenv("MAX_CONSECUTIVE_FAILURES", "5"))
    )
    kill_switch_drawdown_pct: float = field(
        default_factory=lambda: float(os.getenv("KILL_SWITCH_DRAWDOWN_PCT", "10.0"))
    )


@dataclass(frozen=True)
class StrategyConfig:
    """Strategy-specific parameters."""

    min_move_pct: float = field(
        default_factory=lambda: float(os.getenv("MIN_MOVE_PCT", "0.3"))
    )
    safety_margin_bps: float = field(
        default_factory=lambda: float(os.getenv("SAFETY_MARGIN_BPS", "50"))
    )
    rtds_window_seconds: int = field(
        default_factory=lambda: int(os.getenv("RTDS_WINDOW_SECONDS", "120"))
    )


@dataclass(frozen=True)
class LogConfig:
    """Logging configuration."""

    level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    file: str = field(default_factory=lambda: os.getenv("LOG_FILE", "logs/bot.jsonl"))

    def ensure_log_dir(self) -> None:
        Path(self.file).parent.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class BotConfig:
    """Root configuration aggregating all sub-configs."""

    platform: PlatformConfig = field(default_factory=PlatformConfig)
    trading: TradingConfig = field(default_factory=TradingConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    log: LogConfig = field(default_factory=LogConfig)

    def __post_init__(self) -> None:
        self.log.ensure_log_dir()
