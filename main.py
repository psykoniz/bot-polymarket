"""Main orchestrator for the Polymarket Trading Bot.

Pipeline: compliance → discovery → data → signal → cost → risk → exec → log.
Dry-run is the default mode. No real orders without explicit --mode live-*.
"""

import argparse
import asyncio
import logging
import signal
import sys
from functools import partial
from typing import Any

from polymarket_bot.config import BotConfig, TradingConfig
from polymarket_bot.core.api_client import create_api_client
from polymarket_bot.core.compliance import ComplianceError, check_compliance
from polymarket_bot.core.cost_model import CostModel
from polymarket_bot.core.discovery import discover_markets, filter_btc_fast_markets
from polymarket_bot.core.risk_engine import RiskEngine
from polymarket_bot.data.state import BotState
from polymarket_bot.data.ws_client import WSConnection, WSManager
from polymarket_bot.data.ws_handlers import (
    handle_market_message,
    handle_rtds_message,
    handle_user_message,
)
from polymarket_bot.execution.engine import ExecutionEngine
from polymarket_bot.execution.heartbeat import HeartbeatLoop
from polymarket_bot.observability.logger import log_event, setup_logger
from polymarket_bot.observability.metrics import MetricsCollector
from polymarket_bot.observability.reporter import generate_report
from polymarket_bot.strategies.divergence import DivergenceConfig, DivergenceStrategy
from polymarket_bot.utils.timestamps import epoch_ms

logger: logging.Logger | None = None


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description="Polymarket Trading Bot")
    parser.add_argument(
        "--mode",
        choices=["dry-run", "live-taker", "live-maker", "live-dual"],
        default="dry-run",
        help="Trading mode (default: dry-run)",
    )
    parser.add_argument(
        "--report-interval",
        type=int,
        default=3600,
        help="Report generation interval in seconds (default: 3600)",
    )
    return parser.parse_args()


async def run_bot(args: argparse.Namespace) -> None:
    """Main bot loop."""
    global logger

    # --- Configuration ---
    config = BotConfig()
    # Override trading mode from CLI
    trading_config = TradingConfig()
    object.__setattr__(trading_config, "mode", args.mode)

    logger = setup_logger(level=config.log.level, log_file=config.log.file)
    log_event(logger, "bot_starting", {
        "mode": args.mode,
        "platform": config.platform.platform,
    })

    # --- State & Metrics ---
    state = BotState()
    metrics = MetricsCollector()

    # --- Phase 1: Compliance ---
    log_event(logger, "phase_compliance_start")
    try:
        compliance_result = await check_compliance(config)
        log_event(logger, "compliance_passed", compliance_result)
    except ComplianceError as e:
        log_event(logger, "compliance_failed", {"error": str(e)}, level="ERROR")
        logger.error(f"Compliance check failed: {e}")
        return

    # --- Phase 2: API Client ---
    api_client = create_api_client(config)
    await api_client.start()
    log_event(logger, "api_client_started", {"platform": config.platform.platform})

    # Fetch dynamic fee rate
    try:
        fee_rate = await api_client.get_fee_rate()
        log_event(logger, "fee_rate_fetched", {"fee_rate_bps": fee_rate})
    except Exception:
        fee_rate = 200.0
        log_event(logger, "fee_rate_fallback", {"fee_rate_bps": fee_rate}, level="WARNING")

    # --- Phase 3: Discovery ---
    log_event(logger, "phase_discovery_start")
    all_markets = await discover_markets(config, state, tags=["crypto"])
    btc_markets = filter_btc_fast_markets(all_markets)
    log_event(logger, "discovery_complete", {
        "total_markets": len(all_markets),
        "btc_markets": len(btc_markets),
    })

    if not btc_markets:
        log_event(logger, "no_btc_markets_found", level="WARNING")
        logger.warning("No BTC fast markets found. Bot will wait for markets.")

    # --- Phase 4: Cost & Risk ---
    cost_model = CostModel(
        platform=config.platform.platform,
        safety_margin_bps=config.strategy.safety_margin_bps,
    )
    cost_model.update_fee_rate(fee_rate)

    risk_engine = RiskEngine(config=config.risk)

    # --- Phase 5: Strategy ---
    div_config = DivergenceConfig(
        min_move_pct=config.strategy.min_move_pct,
        window_ms=config.strategy.rtds_window_seconds * 1000,
    )
    strategy = DivergenceStrategy(config=div_config)

    # --- Phase 6: Execution ---
    exec_engine = ExecutionEngine(
        trading_config=trading_config,
        cost_model=cost_model,
        risk_engine=risk_engine,
        api_client=api_client,
        metrics=metrics,
    )

    # --- Phase 7: WebSocket Connections ---
    ws_manager = WSManager()

    # Market WS — subscribe to BTC market token IDs
    token_ids = []
    for m in btc_markets:
        if m.token_id_yes:
            token_ids.append(m.token_id_yes)
        if m.token_id_no:
            token_ids.append(m.token_id_no)

    if token_ids:
        market_sub: dict[str, Any] | list[dict[str, Any]]
        if config.platform.is_us:
            market_sub = {"type": "subscribe", "instruments": token_ids[:10]}
        else:
            market_sub = [
                {"auth": {}, "markets": token_ids, "assets_ids": token_ids, "type": "market"}
            ]

        ws_manager.add(WSConnection(
            name="market",
            url=config.platform.ws_market_url,
            on_message=partial(_on_market_msg, state=state, metrics=metrics),
            subscribe_msg=market_sub,
        ))

    # User WS
    if not trading_config.is_dry_run:
        user_sub: dict[str, Any]
        if config.platform.is_us:
            user_sub = {"type": "subscribe", "channels": ["orders", "positions"]}
        else:
            user_sub = {"auth": {}, "type": "user"}

        ws_manager.add(WSConnection(
            name="user",
            url=config.platform.ws_user_url,
            on_message=partial(_on_user_msg, state=state, metrics=metrics),
            subscribe_msg=user_sub,
        ))

    # RTDS WS
    if not config.platform.is_us:
        ws_manager.add(WSConnection(
            name="rtds",
            url=config.platform.ws_rtds_url,
            on_message=partial(_on_rtds_msg, state=state, metrics=metrics),
        ))

    await ws_manager.start_all()
    log_event(logger, "ws_connections_started", {
        "connections": list(ws_manager.connections.keys()),
    })

    # --- Phase 8: Heartbeat ---
    heartbeat = HeartbeatLoop(api_client, state, metrics)
    if not trading_config.is_dry_run:
        await heartbeat.start()

    # --- Phase 9: Main Loop ---
    log_event(logger, "main_loop_starting", {"mode": args.mode})
    logger.info(f"Bot running in {args.mode} mode. Press Ctrl+C to stop.")

    loop = asyncio.get_event_loop()
    stop_event = asyncio.Event()

    def _shutdown(signum: int, frame: Any) -> None:
        logger.info(f"Received signal {signum}, shutting down...")  # type: ignore[union-attr]
        stop_event.set()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    last_report_ms = epoch_ms()
    report_interval_ms = args.report_interval * 1000

    try:
        while not stop_event.is_set():
            # Check kill switch
            if state.kill_switch_active:
                log_event(logger, "kill_switch_active", {
                    "reason": state.kill_switch_reason,
                }, level="ERROR")
                if not trading_config.is_dry_run:
                    cancelled = await api_client.cancel_all()
                    log_event(logger, "cancel_all_on_kill", {"cancelled": cancelled})
                break

            # Evaluate strategy
            signal_result = strategy.evaluate(state)

            if signal_result:
                result = await exec_engine.execute(signal_result, state)
                log_event(logger, "signal_processed", {
                    "strategy": signal_result.strategy,
                    "market": signal_result.market_id,
                    "direction": signal_result.direction,
                    "edge_bps": signal_result.edge_bps,
                    "cost_passed": result.cost_passed,
                    "risk_passed": result.risk_passed,
                    "executed": result.executed,
                    "mode": result.mode,
                    "latency_us": result.latency_us,
                })

            # Periodic report
            now = epoch_ms()
            if now - last_report_ms > report_interval_ms:
                report_path = generate_report(
                    metrics,
                    {"mode": args.mode, "platform": config.platform.platform},
                )
                log_event(logger, "report_generated", {"path": report_path})
                last_report_ms = now

            # Tick interval — avoid busy-waiting
            await asyncio.sleep(0.1)

    except Exception:
        logger.exception("Fatal error in main loop")
    finally:
        # Graceful shutdown
        log_event(logger, "shutdown_start")
        await heartbeat.stop()
        await ws_manager.stop_all()

        if not trading_config.is_dry_run:
            cancelled = await api_client.cancel_all()
            log_event(logger, "shutdown_cancel_all", {"cancelled": cancelled})

        await api_client.stop()

        # Final report
        report_path = generate_report(
            metrics,
            {"mode": args.mode, "platform": config.platform.platform},
        )
        log_event(logger, "final_report", {"path": report_path})

        snapshot = metrics.snapshot()
        log_event(logger, "bot_stopped", snapshot)
        logger.info(f"Bot stopped. Final metrics: {snapshot}")


async def _on_market_msg(
    msg: dict[str, Any],
    state: BotState,
    metrics: MetricsCollector,
) -> None:
    """Dispatch market WS messages."""
    await handle_market_message(msg, state, metrics)


async def _on_user_msg(
    msg: dict[str, Any],
    state: BotState,
    metrics: MetricsCollector,
) -> None:
    """Dispatch user WS messages."""
    await handle_user_message(msg, state, metrics)


async def _on_rtds_msg(
    msg: dict[str, Any],
    state: BotState,
    metrics: MetricsCollector,
) -> None:
    """Dispatch RTDS WS messages."""
    await handle_rtds_message(msg, state, metrics)


def main() -> None:
    """Entry point."""
    args = parse_args()
    asyncio.run(run_bot(args))


if __name__ == "__main__":
    main()
