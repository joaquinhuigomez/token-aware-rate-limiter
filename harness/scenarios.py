"""Test scenarios for the rate limiter harness."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Scenario:
    """Base scenario definition."""

    name: str
    duration_seconds: int
    tenant_load_profiles: dict[str, float]  # tenant_id -> load_factor (fraction of TPM)
    metric_thresholds: dict[str, float] = field(default_factory=dict)
    description: str = ""


@dataclass
class NormalLoad(Scenario):
    """Each agent at 60% of TPM for 5 minutes."""

    name: str = "normal_load"
    duration_seconds: int = 300
    tenant_load_profiles: dict[str, float] = field(default_factory=dict)
    metric_thresholds: dict[str, float] = field(default_factory=lambda: {
        "max_rejection_rate": 0.05,
        "max_p99_latency_ms": 50,
    })
    description: str = "Steady-state: all agents at 60% of their TPM allocation"

    def __post_init__(self) -> None:
        if not self.tenant_load_profiles:
            self.tenant_load_profiles = {}  # populated from config at runtime

    @staticmethod
    def default_load_factor() -> float:
        return 0.6


@dataclass
class Burst(Scenario):
    """30s idle then all agents burst at 200% for 2 minutes."""

    name: str = "burst"
    duration_seconds: int = 150  # 30s idle + 120s burst
    tenant_load_profiles: dict[str, float] = field(default_factory=dict)
    metric_thresholds: dict[str, float] = field(default_factory=lambda: {
        "max_rejection_rate": 0.60,
        "min_rejection_rate": 0.20,
        "max_p99_latency_ms": 100,
    })
    description: str = "30s idle then all agents burst at 200% TPM for 2 minutes"
    idle_seconds: int = 30

    @staticmethod
    def default_load_factor() -> float:
        return 2.0


@dataclass
class Hogging(Scenario):
    """One agent at 300%, others at 50% for 3 minutes."""

    name: str = "hogging"
    duration_seconds: int = 180
    tenant_load_profiles: dict[str, float] = field(default_factory=dict)
    metric_thresholds: dict[str, float] = field(default_factory=lambda: {
        "hog_rejection_rate_min": 0.50,
        "non_hog_rejection_rate_max": 0.10,
        "jains_fairness_min": 0.70,
    })
    description: str = "One agent hogs at 300% TPM, others at 50%"
    hog_load_factor: float = 3.0
    non_hog_load_factor: float = 0.5


@dataclass
class AtCapacity(Scenario):
    """All agents at 110% of TPM for 3 minutes."""

    name: str = "at_capacity"
    duration_seconds: int = 180
    tenant_load_profiles: dict[str, float] = field(default_factory=dict)
    metric_thresholds: dict[str, float] = field(default_factory=lambda: {
        "min_rejection_rate": 0.05,
        "max_rejection_rate": 0.30,
        "max_p99_latency_ms": 100,
    })
    description: str = "All agents at 110% of TPM for 3 minutes"

    @staticmethod
    def default_load_factor() -> float:
        return 1.1


@dataclass
class WithVsWithout(Scenario):
    """Runs Hogging scenario twice: with and without the rate limiter."""

    name: str = "with_vs_without"
    duration_seconds: int = 180
    tenant_load_profiles: dict[str, float] = field(default_factory=dict)
    metric_thresholds: dict[str, float] = field(default_factory=lambda: {
        "fairness_improvement_min": 0.10,
    })
    description: str = "Compares Hogging scenario with and without rate limiter"
    hog_load_factor: float = 3.0
    non_hog_load_factor: float = 0.5


SCENARIOS: dict[str, type[Scenario]] = {
    "normal": NormalLoad,
    "burst": Burst,
    "hogging": Hogging,
    "capacity": AtCapacity,
    "compare": WithVsWithout,
}


def build_scenario(
    scenario_cls: type[Scenario],
    tenant_configs: dict[str, dict],
) -> Scenario:
    """Build a scenario instance with tenant load profiles from config."""
    scenario = scenario_cls()
    profiles: dict[str, float] = {}

    if isinstance(scenario, Hogging) or isinstance(scenario, WithVsWithout):
        tenant_ids = list(tenant_configs.keys())
        if tenant_ids:
            hog_id = tenant_ids[0]
            profiles[hog_id] = scenario.hog_load_factor
            for tid in tenant_ids[1:]:
                profiles[tid] = scenario.non_hog_load_factor
    elif isinstance(scenario, Burst):
        for tid in tenant_configs:
            profiles[tid] = scenario.default_load_factor()
    else:
        load_factor = scenario.default_load_factor() if hasattr(scenario, "default_load_factor") else 1.0
        for tid in tenant_configs:
            profiles[tid] = load_factor

    scenario.tenant_load_profiles = profiles
    return scenario
