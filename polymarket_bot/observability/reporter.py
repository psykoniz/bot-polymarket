"""Report generator for 48-72h dry-run analysis.

Produces a structured summary of bot performance including signal quality,
fill rates, cost analysis, and key hypothesis validation metrics.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from polymarket_bot.observability.metrics import MetricsCollector


def generate_report(
    metrics: MetricsCollector,
    config: dict[str, Any],
    output_dir: str = "reports",
) -> str:
    """Generate a JSON report from collected metrics.

    Args:
        metrics: The metrics collector with accumulated data.
        config: Bot configuration dict for context.
        output_dir: Directory to write the report to.

    Returns:
        Path to the generated report file.
    """
    now = datetime.now(timezone.utc)
    snapshot = metrics.snapshot()

    # Signal quality analysis
    signal_analysis: dict[str, Any] = {}
    if metrics.signals:
        edges = [s.edge_bps for s in metrics.signals]
        costs = [s.total_cost_bps for s in metrics.signals]
        signal_analysis = {
            "avg_edge_bps": round(sum(edges) / len(edges), 2),
            "max_edge_bps": round(max(edges), 2),
            "min_edge_bps": round(min(edges), 2),
            "avg_cost_bps": round(sum(costs) / len(costs), 2),
            "pass_rate": round(
                snapshot["signals_passed_cost_gate"] / snapshot["total_signals"], 4
            )
            if snapshot["total_signals"]
            else 0.0,
        }

    # Latency analysis
    latency_analysis: dict[str, Any] = {}
    if metrics.ws_latencies_us:
        sorted_latencies = sorted(metrics.ws_latencies_us)
        n = len(sorted_latencies)
        latency_analysis = {
            "p50_us": sorted_latencies[n // 2],
            "p95_us": sorted_latencies[int(n * 0.95)],
            "p99_us": sorted_latencies[int(n * 0.99)],
            "max_us": sorted_latencies[-1],
            "count": n,
        }

    # Hypothesis validation
    hypothesis = {
        "description": "RTDS external info predicts CLOB direction in 5-15 min window, net of costs",
        "signals_generated": snapshot["total_signals"],
        "signals_profitable_pre_cost": snapshot["signals_passed_cost_gate"],
        "signals_executed": snapshot["signals_executed"],
        "net_pnl": snapshot["total_pnl"],
        "total_fees_paid": snapshot["total_fees"],
        "verdict": _verdict(snapshot),
    }

    report = {
        "report_generated_at": now.isoformat(),
        "config": config,
        "summary": snapshot,
        "signal_analysis": signal_analysis,
        "latency_analysis": latency_analysis,
        "hypothesis_validation": hypothesis,
    }

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    filename = f"report_{now.strftime('%Y%m%d_%H%M%S')}.json"
    filepath = out_path / filename

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)

    return str(filepath)


def _verdict(snapshot: dict[str, Any]) -> str:
    """Determine hypothesis verdict from metrics."""
    if snapshot["total_signals"] < 10:
        return "INSUFFICIENT_DATA"
    if snapshot["total_pnl"] > 0 and snapshot["fill_rate"] > 0.5:
        return "PROMISING"
    if snapshot["total_pnl"] > 0:
        return "MARGINAL"
    return "NOT_VIABLE"
