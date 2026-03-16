"""Collects and aggregates harness run results."""

from __future__ import annotations

from dataclasses import dataclass, field

from harness.agents import AgentMetrics


@dataclass
class TenantResult:
    """Aggregated results for a single tenant."""

    tenant_id: str
    tokens_consumed: int
    tokens_rejected: int
    rejection_rate: float
    avg_latency_ms: float
    p99_latency_ms: float
    requests_total: int
    requests_rejected: int
    timeline: list[tuple[float, int]] = field(default_factory=list)


@dataclass
class RunResult:
    """Full results from a single scenario run."""

    scenario_name: str
    tenant_results: dict[str, TenantResult]
    total_throughput: int  # total tokens consumed across all tenants
    jains_fairness_index: float
    duration_seconds: float

    @property
    def global_rejection_rate(self) -> float:
        total_sent = sum(
            r.tokens_consumed + r.tokens_rejected for r in self.tenant_results.values()
        )
        total_rejected = sum(r.tokens_rejected for r in self.tenant_results.values())
        return total_rejected / total_sent if total_sent > 0 else 0.0


@dataclass
class ComparisonResult:
    """Side-by-side results for with/without limiter runs."""

    with_limiter: RunResult
    without_limiter: RunResult

    @property
    def fairness_improvement(self) -> float:
        return self.with_limiter.jains_fairness_index - self.without_limiter.jains_fairness_index


def compute_jains_fairness(
    agent_metrics: dict[str, AgentMetrics],
    tenant_tpms: dict[str, float],
) -> float:
    """Compute Jain's fairness index based on each tenant's share of their allocation.

    Fairness = (sum(x_i))^2 / (n * sum(x_i^2))
    where x_i = tokens_allowed / target_tpm (normalized utilization).
    """
    n = len(agent_metrics)
    if n == 0:
        return 1.0

    utilizations: list[float] = []
    for tid, m in agent_metrics.items():
        tpm = tenant_tpms.get(tid, 1.0)
        # Normalize: what fraction of their allocation did they actually consume
        utilization = m.tokens_allowed / tpm if tpm > 0 else 0.0
        utilizations.append(utilization)

    sum_x = sum(utilizations)
    sum_x2 = sum(x * x for x in utilizations)
    if sum_x2 == 0:
        return 1.0
    return (sum_x ** 2) / (n * sum_x2)


def build_run_result(
    scenario_name: str,
    agent_metrics: dict[str, AgentMetrics],
    tenant_tpms: dict[str, float],
) -> RunResult:
    """Build a RunResult from raw agent metrics."""
    tenant_results: dict[str, TenantResult] = {}
    max_duration = 0.0

    for tid, m in agent_metrics.items():
        tenant_results[tid] = TenantResult(
            tenant_id=tid,
            tokens_consumed=m.tokens_allowed,
            tokens_rejected=m.tokens_rejected,
            rejection_rate=m.rejection_rate,
            avg_latency_ms=m.avg_latency_ms,
            p99_latency_ms=m.p99_latency_ms,
            requests_total=m.requests_sent,
            requests_rejected=m.requests_rejected,
            timeline=m.consumption_timeline,
        )
        if m.duration_seconds > max_duration:
            max_duration = m.duration_seconds

    total_throughput = sum(r.tokens_consumed for r in tenant_results.values())
    fairness = compute_jains_fairness(agent_metrics, tenant_tpms)

    return RunResult(
        scenario_name=scenario_name,
        tenant_results=tenant_results,
        total_throughput=total_throughput,
        jains_fairness_index=fairness,
        duration_seconds=max_duration,
    )
