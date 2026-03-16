"""Harness orchestrator: loads config, runs scenarios, reports results."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import time
from pathlib import Path

import httpx
import yaml

from harness.agents import PassthroughAgent, SimulatedAgent
from harness.metrics_collector import (
    ComparisonResult,
    RunResult,
    build_run_result,
)
from harness.report import generate_report
from harness.scenarios import (
    SCENARIOS,
    Burst,
    Hogging,
    WithVsWithout,
    build_scenario,
)

PROJECT_ROOT = Path(__file__).parent.parent


def load_config(config_path: str) -> dict[str, dict]:
    """Load tenant configs from YAML. Returns {tenant_id: {max_tokens, burst_multiplier, tier}}."""
    with open(config_path) as f:
        data = yaml.safe_load(f)
    return data.get("tenants", {})


async def wait_for_server(base_url: str, timeout: float = 15.0) -> bool:
    """Wait until the server responds to /health."""
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get("/health")
                if resp.status_code == 200:
                    return True
            except httpx.RequestError:
                pass
            await asyncio.sleep(0.5)
    return False


async def run_scenario(
    scenario_name: str,
    tenant_configs: dict[str, dict],
    base_url: str = "http://localhost:8000",
    use_limiter: bool = True,
) -> RunResult:
    """Run a single scenario and return results."""
    scenario_cls = SCENARIOS[scenario_name]
    scenario = build_scenario(scenario_cls, tenant_configs)

    print(f"\n{'='*60}")
    print(f"  Scenario: {scenario.name}")
    print(f"  {scenario.description}")
    print(f"  Duration: {scenario.duration_seconds}s")
    print(f"{'='*60}")

    # Build agents
    agents: dict[str, SimulatedAgent] = {}
    for tid, load_factor in scenario.tenant_load_profiles.items():
        cfg = tenant_configs.get(tid, {"max_tokens": 100000})
        target_tpm = cfg.get("max_tokens", 100000) * load_factor

        if use_limiter:
            agent = SimulatedAgent(
                tenant_id=tid,
                target_tpm=target_tpm,
                base_url=base_url,
            )
        else:
            agent = PassthroughAgent(
                tenant_id=tid,
                target_tpm=target_tpm,
                base_url=base_url,
            )
        agents[tid] = agent

    # Determine delay for burst scenario
    delay = 0.0
    if isinstance(scenario, Burst):
        delay = scenario.idle_seconds

    # Run all agents concurrently
    tasks = {
        tid: asyncio.create_task(agent.run(scenario.duration_seconds, delay_seconds=delay))
        for tid, agent in agents.items()
    }

    agent_metrics = {}
    for tid, task in tasks.items():
        agent_metrics[tid] = await task

    # Build TPM map for fairness calculation
    tenant_tpms = {
        tid: cfg.get("max_tokens", 100000)
        for tid, cfg in tenant_configs.items()
        if tid in agent_metrics
    }

    result = build_run_result(scenario.name, agent_metrics, tenant_tpms)
    _print_result_summary(result)
    return result


def _print_result_summary(result: RunResult) -> None:
    """Print a summary table to stdout."""
    print(f"\n  Jain's fairness index: {result.jains_fairness_index:.4f}")
    print(f"  Total throughput: {result.total_throughput:,} tokens")
    print(f"  {'Tenant':<20} {'Consumed':>12} {'Rejected':>12} {'Rej%':>8} "
          f"{'Avg ms':>8} {'P99 ms':>8} {'Reqs':>8}")
    print(f"  {'-'*20} {'-'*12} {'-'*12} {'-'*8} {'-'*8} {'-'*8} {'-'*8}")
    for tid, tr in sorted(result.tenant_results.items()):
        print(f"  {tid:<20} {tr.tokens_consumed:>12,} {tr.tokens_rejected:>12,} "
              f"{tr.rejection_rate:>7.1%} {tr.avg_latency_ms:>8.2f} "
              f"{tr.p99_latency_ms:>8.2f} {tr.requests_total:>8,}")


def check_thresholds(result: RunResult, scenario_name: str) -> list[str]:
    """Check metric thresholds and return list of failures."""
    scenario_cls = SCENARIOS[scenario_name]
    scenario = build_scenario(scenario_cls, {})
    thresholds = scenario.metric_thresholds
    failures: list[str] = []

    for metric, threshold in thresholds.items():
        if metric == "max_rejection_rate":
            actual = result.global_rejection_rate
            if actual > threshold:
                failures.append(f"FAIL: {metric} = {actual:.3f} > {threshold:.3f}")
            else:
                print(f"  PASS: {metric} = {actual:.3f} <= {threshold:.3f}")

        elif metric == "min_rejection_rate":
            actual = result.global_rejection_rate
            if actual < threshold:
                failures.append(f"FAIL: {metric} = {actual:.3f} < {threshold:.3f}")
            else:
                print(f"  PASS: {metric} = {actual:.3f} >= {threshold:.3f}")

        elif metric == "max_p99_latency_ms":
            worst = max(
                (tr.p99_latency_ms for tr in result.tenant_results.values()), default=0.0
            )
            if worst > threshold:
                failures.append(f"FAIL: {metric} = {worst:.2f} > {threshold:.2f}")
            else:
                print(f"  PASS: {metric} = {worst:.2f} <= {threshold:.2f}")

        elif metric == "jains_fairness_min":
            if result.jains_fairness_index < threshold:
                failures.append(
                    f"FAIL: {metric} = {result.jains_fairness_index:.4f} < {threshold:.4f}"
                )
            else:
                print(f"  PASS: {metric} = {result.jains_fairness_index:.4f} >= {threshold:.4f}")

    return failures


async def run_all(config_path: str, scenario_names: list[str], base_url: str) -> None:
    """Run specified scenarios and generate report."""
    tenant_configs = load_config(config_path)
    print(f"Loaded {len(tenant_configs)} tenants from {config_path}")

    # Check server is reachable
    print(f"Checking server at {base_url}...")
    if not await wait_for_server(base_url):
        print("ERROR: Server not reachable. Start it with:")
        print(f"  TRL_CONFIG={config_path} uvicorn server.app:app --host 0.0.0.0 --port 8000")
        sys.exit(1)
    print("Server is healthy.\n")

    results: list[RunResult] = []
    comparison: ComparisonResult | None = None
    all_failures: list[str] = []

    for name in scenario_names:
        if name == "compare":
            # Run hogging with limiter
            with_result = await run_scenario("hogging", tenant_configs, base_url, use_limiter=True)
            # Run hogging without limiter (passthrough)
            without_result = await run_scenario(
                "hogging", tenant_configs, base_url, use_limiter=False
            )
            comparison = ComparisonResult(
                with_limiter=with_result, without_limiter=without_result
            )
            results.append(with_result)
            # Check fairness improvement
            improvement = comparison.fairness_improvement
            threshold = 0.10
            if improvement < threshold:
                all_failures.append(
                    f"FAIL: fairness_improvement = {improvement:+.4f} < {threshold:.4f}"
                )
            else:
                print(f"  PASS: fairness_improvement = {improvement:+.4f} >= {threshold:.4f}")
        else:
            result = await run_scenario(name, tenant_configs, base_url)
            results.append(result)
            failures = check_thresholds(result, name)
            all_failures.extend(failures)

    # Generate report
    report_path = generate_report(results, comparison)
    print(f"\nReport generated: {report_path}")

    if all_failures:
        print(f"\n{'='*60}")
        print(f"  {len(all_failures)} threshold(s) FAILED:")
        for f in all_failures:
            print(f"    {f}")
        print(f"{'='*60}")
    else:
        print(f"\n  All thresholds PASSED.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Token Rate Limiter Test Harness")
    parser.add_argument(
        "--config",
        default="configs/openclaw_4agents.yaml",
        help="Path to tenant config YAML",
    )
    parser.add_argument(
        "--scenario",
        default="all",
        choices=["all", "normal", "burst", "hogging", "capacity", "compare"],
        help="Which scenario(s) to run",
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="Base URL of the running server",
    )
    args = parser.parse_args()

    if args.scenario == "all":
        scenario_names = ["normal", "burst", "hogging", "capacity", "compare"]
    else:
        scenario_names = [args.scenario]

    asyncio.run(run_all(args.config, scenario_names, args.base_url))


if __name__ == "__main__":
    main()
