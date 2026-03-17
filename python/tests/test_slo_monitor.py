"""
Unit tests for the SLO Monitor module.
Tests SLO calculations, error budget computation, and alerting logic.
"""

import pytest
from slo_monitor.monitor import (
    SLOConfig,
    SLOMonitor,
    SLOResult,
    PrometheusClient,
    format_report,
)


class FakePrometheusClient:
    """Fake Prometheus client for testing."""

    def __init__(self, responses: dict = None):
        self.responses = responses or {}
        self.queries_executed = []

    def query(self, promql: str) -> float | None:
        self.queries_executed.append(promql)
        # Return based on window in query
        if "720h" in promql:
            return self.responses.get("full_window", 99.95)
        elif "1h" in promql:
            return self.responses.get("1h", 99.9)
        elif "6h" in promql:
            return self.responses.get("6h", 99.92)
        return None

    def query_range(self, promql, start, end, step="1m"):
        return []


@pytest.fixture
def slo_config():
    return SLOConfig(
        name="Test Availability",
        slo_target=99.9,
        window_hours=720,
        burn_rate_threshold=14.4,
        burn_rate_slow_threshold=6.0,
    )


@pytest.fixture
def healthy_prom():
    return FakePrometheusClient({
        "full_window": 99.98,
        "1h": 99.999,
        "6h": 99.999,
    })


@pytest.fixture
def degraded_prom():
    return FakePrometheusClient({
        "full_window": 99.85,
        "1h": 98.0,
        "6h": 99.0,
    })


@pytest.fixture
def critical_prom():
    return FakePrometheusClient({
        "full_window": 99.5,
        "1h": 95.0,
        "6h": 97.0,
    })


class TestSLOConfig:
    def test_default_values(self):
        config = SLOConfig(name="test", slo_target=99.9)
        assert config.window_hours == 720
        assert config.burn_rate_threshold == 14.4
        assert config.burn_rate_slow_threshold == 6.0

    def test_custom_values(self):
        config = SLOConfig(
            name="custom",
            slo_target=99.95,
            window_hours=168,
            burn_rate_threshold=10.0,
        )
        assert config.slo_target == 99.95
        assert config.window_hours == 168


class TestSLOMonitorHealthy:
    """Tests for healthy SLO state (no alerts)."""

    def test_no_alert_when_healthy(self, slo_config, healthy_prom):
        monitor = SLOMonitor(healthy_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert not result.is_alerting
        assert result.alert_severity is None

    def test_current_sli_matches(self, slo_config, healthy_prom):
        monitor = SLOMonitor(healthy_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert result.current_sli == 99.98

    def test_error_budget_positive(self, slo_config, healthy_prom):
        monitor = SLOMonitor(healthy_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert result.error_budget_remaining > 0
        assert result.error_budget_consumed_pct < 100

    def test_error_budget_total(self, slo_config, healthy_prom):
        monitor = SLOMonitor(healthy_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        # 100 - 99.9 = 0.1
        assert result.error_budget_total == 0.1


class TestSLOMonitorDegraded:
    """Tests for degraded SLO state."""

    def test_budget_consumption_increases(self, slo_config, degraded_prom):
        monitor = SLOMonitor(degraded_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        # 99.85 means 0.15% error rate, budget is 0.1%
        # Budget consumed > 100%
        assert result.error_budget_consumed_pct > 100

    def test_remaining_budget_zero_when_exceeded(self, slo_config, degraded_prom):
        monitor = SLOMonitor(degraded_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert result.error_budget_remaining == 0.0


class TestSLOMonitorCritical:
    """Tests for critical alerting state."""

    def test_critical_alert_fires(self, slo_config, critical_prom):
        monitor = SLOMonitor(critical_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        # 5% error in 1h with 0.1% budget and 720h window
        # burn_rate_1h = (5 / 0.1) * 720 = 36000 >> 14.4
        assert result.is_alerting
        assert result.alert_severity == "critical"

    def test_high_burn_rate(self, slo_config, critical_prom):
        monitor = SLOMonitor(critical_prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert result.burn_rate_1h > slo_config.burn_rate_threshold


class TestSLOMonitorEdgeCases:
    """Edge case tests."""

    def test_no_data_returns_default(self, slo_config):
        prom = FakePrometheusClient({"full_window": 99.95, "1h": 99.95, "6h": 99.95})
        monitor = SLOMonitor(prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert result.current_sli == 99.95

    def test_perfect_availability(self, slo_config):
        prom = FakePrometheusClient({
            "full_window": 100.0,
            "1h": 100.0,
            "6h": 100.0,
        })
        monitor = SLOMonitor(prom)
        result = monitor.evaluate_availability_slo(slo_config)

        assert result.error_budget_consumed_pct == 0.0
        assert result.burn_rate_1h == 0.0

    def test_check_all_slos(self, healthy_prom):
        configs = [
            SLOConfig(name="SLO-1", slo_target=99.9),
            SLOConfig(name="SLO-2", slo_target=99.95),
        ]
        monitor = SLOMonitor(healthy_prom)
        results = monitor.check_all_slos(configs)

        assert len(results) == 2
        assert results[0].config.name == "SLO-1"
        assert results[1].config.name == "SLO-2"


class TestFormatReport:
    def test_report_contains_slo_name(self, slo_config, healthy_prom):
        monitor = SLOMonitor(healthy_prom)
        results = monitor.check_all_slos([slo_config])
        report = format_report(results)

        assert "Test Availability" in report
        assert "99.9%" in report

    def test_report_shows_alerting(self, slo_config, critical_prom):
        monitor = SLOMonitor(critical_prom)
        results = monitor.check_all_slos([slo_config])
        report = format_report(results)

        assert "ALERTING" in report
        assert "CRITICAL" in report
