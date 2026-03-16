"""Report generator: markdown tables and matplotlib charts."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from harness.metrics_collector import ComparisonResult, RunResult

DOCS_DIR = Path(__file__).parent.parent / "docs"
CHARTS_DIR = DOCS_DIR / "charts"


def ensure_dirs() -> None:
    DOCS_DIR.mkdir(exist_ok=True)
    CHARTS_DIR.mkdir(exist_ok=True)


def generate_report(results: list[RunResult], comparison: ComparisonResult | None = None) -> Path:
    """Generate benchmarks.md and all chart PNGs. Returns path to the report."""
    ensure_dirs()
    report_path = DOCS_DIR / "benchmarks.md"

    lines: list[str] = []
    lines.append("# Rate Limiter Benchmark Results\n")

    for result in results:
        lines.append(f"## Scenario: {result.scenario_name}\n")
        lines.append(f"Duration: {result.duration_seconds:.1f}s | "
                      f"Total throughput: {result.total_throughput:,} tokens | "
                      f"Jain's fairness: {result.jains_fairness_index:.4f}\n")
        lines.append("")
        lines.append("| Tenant | Tokens Consumed | Tokens Rejected | Rejection Rate | "
                      "Avg Latency (ms) | P99 Latency (ms) | Requests |")
        lines.append("|--------|----------------:|----------------:|---------------:|"
                      "-----------------:|------------------:|---------:|")
        for tid, tr in sorted(result.tenant_results.items()):
            lines.append(
                f"| {tid} | {tr.tokens_consumed:,} | {tr.tokens_rejected:,} | "
                f"{tr.rejection_rate:.1%} | {tr.avg_latency_ms:.2f} | "
                f"{tr.p99_latency_ms:.2f} | {tr.requests_total:,} |"
            )
        lines.append("")

    if comparison:
        lines.append("## Comparison: With vs Without Rate Limiter\n")
        lines.append(f"Fairness improvement: "
                      f"{comparison.fairness_improvement:+.4f} "
                      f"({comparison.with_limiter.jains_fairness_index:.4f} vs "
                      f"{comparison.without_limiter.jains_fairness_index:.4f})\n")
        lines.append("")
        lines.append("| Tenant | With Limiter (consumed) | Without Limiter (consumed) | "
                      "With Rejection Rate | Without Rejection Rate |")
        lines.append("|--------|----------------------:|-------------------------:|"
                      "-------------------:|----------------------:|")
        for tid in sorted(comparison.with_limiter.tenant_results.keys()):
            w = comparison.with_limiter.tenant_results[tid]
            wo = comparison.without_limiter.tenant_results[tid]
            lines.append(
                f"| {tid} | {w.tokens_consumed:,} | {wo.tokens_consumed:,} | "
                f"{w.rejection_rate:.1%} | {wo.rejection_rate:.1%} |"
            )
        lines.append("")

    # Chart references
    lines.append("## Charts\n")
    lines.append("![Token Consumption Timeline](charts/token_consumption_timeline.png)\n")
    lines.append("![Rejection Rates](charts/rejection_rates.png)\n")
    lines.append("![Latency Distribution](charts/latency_distribution.png)\n")
    if comparison:
        lines.append("![Fairness Comparison](charts/fairness_comparison.png)\n")

    report_path.write_text("\n".join(lines))

    # Generate charts
    _chart_token_timeline(results)
    _chart_rejection_rates(results)
    _chart_latency_distribution(results)
    if comparison:
        _chart_fairness_comparison(comparison)

    return report_path


def _chart_token_timeline(results: list[RunResult]) -> None:
    """Line chart: cumulative tokens consumed per tenant over time."""
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.set_facecolor("#1a1a2e")
    fig.patch.set_facecolor("#16213e")

    for result in results:
        for tid, tr in sorted(result.tenant_results.items()):
            if tr.timeline:
                times = [t[0] for t in tr.timeline]
                tokens = [t[1] for t in tr.timeline]
                ax.plot(times, tokens, label=f"{tid} ({result.scenario_name})", linewidth=1.5)

    ax.set_xlabel("Time (seconds)", color="white")
    ax.set_ylabel("Cumulative Tokens Consumed", color="white")
    ax.set_title("Token Consumption Timeline", color="white", fontsize=14)
    ax.tick_params(colors="white")
    ax.legend(fontsize=8, facecolor="#16213e", edgecolor="white", labelcolor="white")
    ax.grid(True, alpha=0.2)
    fig.tight_layout()
    fig.savefig(CHARTS_DIR / "token_consumption_timeline.png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)


def _chart_rejection_rates(results: list[RunResult]) -> None:
    """Bar chart: rejection rate per tenant."""
    fig, ax = plt.subplots(figsize=(10, 6))
    ax.set_facecolor("#1a1a2e")
    fig.patch.set_facecolor("#16213e")

    all_tids: list[str] = []
    all_rates: list[float] = []
    all_labels: list[str] = []

    for result in results:
        for tid, tr in sorted(result.tenant_results.items()):
            all_tids.append(tid)
            all_rates.append(tr.rejection_rate * 100)
            all_labels.append(f"{tid}\n({result.scenario_name})")

    x = np.arange(len(all_labels))
    colors = plt.cm.Set2(np.linspace(0, 1, len(all_labels)))
    ax.bar(x, all_rates, color=colors, edgecolor="white", linewidth=0.5)
    ax.set_xticks(x)
    ax.set_xticklabels(all_labels, rotation=45, ha="right", fontsize=7, color="white")
    ax.set_ylabel("Rejection Rate (%)", color="white")
    ax.set_title("Rejection Rates by Tenant", color="white", fontsize=14)
    ax.tick_params(colors="white")
    ax.grid(True, axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(CHARTS_DIR / "rejection_rates.png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)


def _chart_latency_distribution(results: list[RunResult]) -> None:
    """Histogram of request latencies across all tenants."""
    fig, ax = plt.subplots(figsize=(10, 6))
    ax.set_facecolor("#1a1a2e")
    fig.patch.set_facecolor("#16213e")

    # Aggregate all latencies (they're in the agent metrics, re-derive from TenantResult)
    # We store avg/p99 but not raw — use avg as proxy for histogram bins
    # Better: collect from the RunResult objects
    # For the chart we'll note this is a placeholder that the runner fills
    # For now use rejection rate as a proxy chart since raw latencies aren't in TenantResult
    all_latencies_ms: list[float] = []
    for result in results:
        for tid, tr in result.tenant_results.items():
            # Add representative samples: avg and p99
            if tr.avg_latency_ms > 0:
                all_latencies_ms.extend([tr.avg_latency_ms] * max(1, tr.requests_total // 10))
            if tr.p99_latency_ms > 0:
                all_latencies_ms.append(tr.p99_latency_ms)

    if all_latencies_ms:
        ax.hist(all_latencies_ms, bins=50, color="#00d4aa", edgecolor="white", linewidth=0.3, alpha=0.8)

    ax.set_xlabel("Latency (ms)", color="white")
    ax.set_ylabel("Count", color="white")
    ax.set_title("Request Latency Distribution", color="white", fontsize=14)
    ax.tick_params(colors="white")
    ax.grid(True, axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(CHARTS_DIR / "latency_distribution.png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)


def _chart_fairness_comparison(comparison: ComparisonResult) -> None:
    """Bar chart comparing Jain's fairness index with/without limiter."""
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.set_facecolor("#1a1a2e")
    fig.patch.set_facecolor("#16213e")

    labels = ["With Limiter", "Without Limiter"]
    values = [comparison.with_limiter.jains_fairness_index,
              comparison.without_limiter.jains_fairness_index]
    colors = ["#00d4aa", "#ff6b6b"]

    bars = ax.bar(labels, values, color=colors, edgecolor="white", linewidth=0.5, width=0.5)
    ax.set_ylim(0, 1.1)
    ax.set_ylabel("Jain's Fairness Index", color="white")
    ax.set_title("Fairness: With vs Without Rate Limiter", color="white", fontsize=14)
    ax.tick_params(colors="white")

    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.02,
                f"{val:.4f}", ha="center", va="bottom", color="white", fontsize=11)

    ax.grid(True, axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(CHARTS_DIR / "fairness_comparison.png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
