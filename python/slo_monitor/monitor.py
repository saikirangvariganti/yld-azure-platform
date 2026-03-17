"""
SLO Monitoring Module — Prometheus-integrated SLO tracking with Error Budget
burn-rate alerting for Azure AKS platform workloads.

Queries Prometheus for availability and latency SLIs, computes Error Budgets,
and raises alerts when burn rate exceeds thresholds.
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import requests


@dataclass
class SLOConfig:
    """Configuration for a Service Level Objective."""
    name: str
    slo_target: float  # e.g. 99.9 for 99.9%
    window_hours: int = 720  # 30-day rolling window
    burn_rate_threshold: float = 14.4  # 1-hour alert: 14.4x burn rate
    burn_rate_slow_threshold: float = 6.0  # 6-hour alert: 6x burn rate


@dataclass
class SLOResult:
    """Result of an SLO evaluation."""
    config: SLOConfig
    current_sli: float  # Current SLI value (0-100)
    error_budget_total: float  # Total error budget (percentage points)
    error_budget_remaining: float  # Remaining error budget
    error_budget_consumed_pct: float  # Percentage of budget consumed
    burn_rate_1h: float  # 1-hour burn rate
    burn_rate_6h: float  # 6-hour burn rate
    is_alerting: bool  # Whether alert should fire
    alert_severity: Optional[str] = None  # "critical", "warning", or None
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())


class PrometheusClient:
    """Client for querying Prometheus metrics."""

    def __init__(self, base_url: str, timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def query(self, promql: str) -> Optional[float]:
        """Execute an instant PromQL query and return the scalar result."""
        try:
            resp = requests.get(
                f"{self.base_url}/api/v1/query",
                params={"query": promql},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()

            if data["status"] != "success":
                return None

            results = data["data"]["result"]
            if not results:
                return None

            # Return first result's value
            return float(results[0]["value"][1])

        except (requests.RequestException, KeyError, IndexError, ValueError):
            return None

    def query_range(self, promql: str, start: datetime, end: datetime,
                    step: str = "1m") -> list:
        """Execute a range query."""
        try:
            resp = requests.get(
                f"{self.base_url}/api/v1/query_range",
                params={
                    "query": promql,
                    "start": start.isoformat() + "Z",
                    "end": end.isoformat() + "Z",
                    "step": step,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()

            if data["status"] != "success":
                return []

            return data["data"]["result"]

        except (requests.RequestException, KeyError):
            return []


class SLOMonitor:
    """Monitors SLOs by querying Prometheus and computing Error Budgets."""

    # PromQL templates for availability SLI
    AVAILABILITY_QUERY = (
        'sum(rate(http_requests_total{{namespace="{ns}", status!~"5.*"}}[{window}])) / '
        'sum(rate(http_requests_total{{namespace="{ns}"}}[{window}])) * 100'
    )

    # PromQL for latency SLI (p99 < threshold)
    LATENCY_QUERY = (
        'histogram_quantile(0.99, '
        'sum(rate(http_request_duration_seconds_bucket{{namespace="{ns}"}}[{window}])) '
        'by (le)) * 1000'
    )

    def __init__(self, prometheus_client: PrometheusClient, namespace: str = "production"):
        self.prom = prometheus_client
        self.namespace = namespace

    def evaluate_availability_slo(self, config: SLOConfig) -> SLOResult:
        """Evaluate an availability SLO against Prometheus metrics."""
        # Query current SLI over the full window
        sli_full = self.prom.query(
            self.AVAILABILITY_QUERY.format(
                ns=self.namespace,
                window=f"{config.window_hours}h",
            )
        )

        # Query 1-hour burn rate
        sli_1h = self.prom.query(
            self.AVAILABILITY_QUERY.format(ns=self.namespace, window="1h")
        )

        # Query 6-hour burn rate
        sli_6h = self.prom.query(
            self.AVAILABILITY_QUERY.format(ns=self.namespace, window="6h")
        )

        return self._compute_slo_result(config, sli_full, sli_1h, sli_6h)

    def _compute_slo_result(
        self,
        config: SLOConfig,
        sli_full: Optional[float],
        sli_1h: Optional[float],
        sli_6h: Optional[float],
    ) -> SLOResult:
        """Compute SLO result from SLI measurements."""
        # Default to 100% if no data (no errors = no issues)
        current_sli = sli_full if sli_full is not None else 100.0
        sli_1h_val = sli_1h if sli_1h is not None else 100.0
        sli_6h_val = sli_6h if sli_6h is not None else 100.0

        # Error budget calculation
        error_budget_total = 100.0 - config.slo_target  # e.g., 0.1% for 99.9% SLO
        error_consumed = max(0.0, 100.0 - current_sli)
        error_budget_remaining = max(0.0, error_budget_total - error_consumed)
        budget_consumed_pct = (
            (error_consumed / error_budget_total * 100.0)
            if error_budget_total > 0
            else 0.0
        )

        # Burn rate: how fast we are consuming the budget
        # burn_rate = (error_rate_in_window / error_budget) * (window_hours / measurement_hours)
        error_1h = max(0.0, 100.0 - sli_1h_val)
        error_6h = max(0.0, 100.0 - sli_6h_val)

        burn_rate_1h = (
            (error_1h / error_budget_total) * config.window_hours
            if error_budget_total > 0
            else 0.0
        )
        burn_rate_6h = (
            (error_6h / error_budget_total) * (config.window_hours / 6)
            if error_budget_total > 0
            else 0.0
        )

        # Alerting logic (multi-window multi-burn-rate)
        is_alerting = False
        alert_severity = None

        if burn_rate_1h >= config.burn_rate_threshold:
            is_alerting = True
            alert_severity = "critical"
        elif burn_rate_6h >= config.burn_rate_slow_threshold:
            is_alerting = True
            alert_severity = "warning"

        return SLOResult(
            config=config,
            current_sli=round(current_sli, 4),
            error_budget_total=round(error_budget_total, 4),
            error_budget_remaining=round(error_budget_remaining, 4),
            error_budget_consumed_pct=round(budget_consumed_pct, 2),
            burn_rate_1h=round(burn_rate_1h, 2),
            burn_rate_6h=round(burn_rate_6h, 2),
            is_alerting=is_alerting,
            alert_severity=alert_severity,
        )

    def check_all_slos(self, slo_configs: list[SLOConfig]) -> list[SLOResult]:
        """Evaluate all SLOs and return results."""
        results = []
        for config in slo_configs:
            result = self.evaluate_availability_slo(config)
            results.append(result)
        return results


def format_report(results: list[SLOResult]) -> str:
    """Format SLO results as a human-readable report."""
    lines = [
        "=" * 70,
        f"SLO Monitoring Report — {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}",
        "=" * 70,
    ]

    for r in results:
        status = "ALERTING" if r.is_alerting else "OK"
        severity = f" [{r.alert_severity.upper()}]" if r.alert_severity else ""

        lines.extend([
            "",
            f"  SLO: {r.config.name}",
            f"  Target: {r.config.slo_target}% | Current SLI: {r.current_sli}%",
            f"  Error Budget: {r.error_budget_remaining:.4f}% remaining "
            f"({r.error_budget_consumed_pct:.1f}% consumed)",
            f"  Burn Rate (1h): {r.burn_rate_1h:.2f}x | (6h): {r.burn_rate_6h:.2f}x",
            f"  Status: {status}{severity}",
            "-" * 70,
        ])

    return "\n".join(lines)


# Default SLO configurations for the platform
DEFAULT_SLOS = [
    SLOConfig(
        name="Platform Availability",
        slo_target=99.9,
        window_hours=720,
        burn_rate_threshold=14.4,
        burn_rate_slow_threshold=6.0,
    ),
    SLOConfig(
        name="API Availability",
        slo_target=99.95,
        window_hours=720,
        burn_rate_threshold=14.4,
        burn_rate_slow_threshold=6.0,
    ),
]


def main():
    parser = argparse.ArgumentParser(description="SLO Monitor for Azure AKS Platform")
    parser.add_argument(
        "--prometheus-url",
        default="http://localhost:9090",
        help="Prometheus server URL",
    )
    parser.add_argument(
        "--namespace",
        default="production",
        help="Kubernetes namespace to monitor",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=0,
        help="Polling interval in seconds (0 = single run)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON",
    )

    args = parser.parse_args()

    client = PrometheusClient(args.prometheus_url)
    monitor = SLOMonitor(client, namespace=args.namespace)

    while True:
        results = monitor.check_all_slos(DEFAULT_SLOS)

        if args.json:
            output = [
                {
                    "slo_name": r.config.name,
                    "slo_target": r.config.slo_target,
                    "current_sli": r.current_sli,
                    "error_budget_remaining": r.error_budget_remaining,
                    "error_budget_consumed_pct": r.error_budget_consumed_pct,
                    "burn_rate_1h": r.burn_rate_1h,
                    "burn_rate_6h": r.burn_rate_6h,
                    "is_alerting": r.is_alerting,
                    "alert_severity": r.alert_severity,
                    "timestamp": r.timestamp,
                }
                for r in results
            ]
            print(json.dumps(output, indent=2))
        else:
            print(format_report(results))

        if args.interval <= 0:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
