"""Simulated agent traffic generators."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field

import httpx


@dataclass
class AgentMetrics:
    """Accumulated metrics for one simulated agent."""

    tokens_sent: int = 0
    tokens_allowed: int = 0
    tokens_rejected: int = 0
    requests_sent: int = 0
    requests_allowed: int = 0
    requests_rejected: int = 0
    latencies: list[float] = field(default_factory=list)
    start_time: float = 0.0
    end_time: float = 0.0
    # Time-series for charts: list of (timestamp, tokens_consumed_cumulative)
    consumption_timeline: list[tuple[float, int]] = field(default_factory=list)

    @property
    def duration_seconds(self) -> float:
        return self.end_time - self.start_time if self.end_time > self.start_time else 0.0

    @property
    def rejection_rate(self) -> float:
        return self.tokens_rejected / self.tokens_sent if self.tokens_sent > 0 else 0.0

    @property
    def avg_latency_ms(self) -> float:
        return (sum(self.latencies) / len(self.latencies) * 1000) if self.latencies else 0.0

    @property
    def p99_latency_ms(self) -> float:
        if not self.latencies:
            return 0.0
        sorted_lats = sorted(self.latencies)
        idx = int(len(sorted_lats) * 0.99)
        return sorted_lats[min(idx, len(sorted_lats) - 1)] * 1000


class SimulatedAgent:
    """Sends consume requests to the rate limiter API at a target TPM."""

    def __init__(
        self,
        tenant_id: str,
        target_tpm: float,
        request_size_range: tuple[int, int] = (100, 5000),
        base_url: str = "http://localhost:8000",
    ):
        self.tenant_id = tenant_id
        self.target_tpm = target_tpm
        self.request_size_min, self.request_size_max = request_size_range
        self.base_url = base_url
        self.metrics = AgentMetrics()
        self._stop_event = asyncio.Event()

    def _random_request_size(self) -> int:
        return random.randint(self.request_size_min, self.request_size_max)

    def _compute_interval(self, avg_tokens: float) -> float:
        """Seconds between requests to hit target_tpm."""
        if self.target_tpm <= 0:
            return 1.0
        requests_per_minute = self.target_tpm / avg_tokens
        requests_per_second = requests_per_minute / 60.0
        return 1.0 / requests_per_second if requests_per_second > 0 else 1.0

    async def run(self, duration_seconds: int, delay_seconds: float = 0.0) -> AgentMetrics:
        """Run the agent for the specified duration, returning collected metrics."""
        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)

        self.metrics = AgentMetrics(start_time=time.monotonic())
        avg_tokens = (self.request_size_min + self.request_size_max) / 2
        interval = self._compute_interval(avg_tokens)
        deadline = time.monotonic() + duration_seconds

        async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as client:
            while time.monotonic() < deadline and not self._stop_event.is_set():
                tokens = self._random_request_size()
                self.metrics.tokens_sent += tokens
                self.metrics.requests_sent += 1

                t0 = time.monotonic()
                try:
                    resp = await client.post(
                        "/consume",
                        json={"tenant_id": self.tenant_id, "tokens": tokens},
                    )
                    latency = time.monotonic() - t0
                    self.metrics.latencies.append(latency)

                    if resp.status_code == 200:
                        data = resp.json()
                        if data.get("allowed"):
                            self.metrics.tokens_allowed += tokens
                            self.metrics.requests_allowed += 1
                        else:
                            self.metrics.tokens_rejected += tokens
                            self.metrics.requests_rejected += 1
                    else:
                        self.metrics.tokens_rejected += tokens
                        self.metrics.requests_rejected += 1
                except httpx.RequestError:
                    latency = time.monotonic() - t0
                    self.metrics.latencies.append(latency)
                    self.metrics.tokens_rejected += tokens
                    self.metrics.requests_rejected += 1

                # Record timeline point
                elapsed = time.monotonic() - self.metrics.start_time
                self.metrics.consumption_timeline.append(
                    (elapsed, self.metrics.tokens_allowed)
                )

                # Add jitter: +/- 20% of interval
                jittered = interval * random.uniform(0.8, 1.2)
                await asyncio.sleep(max(0.01, jittered))

        self.metrics.end_time = time.monotonic()
        return self.metrics

    def stop(self) -> None:
        """Signal the agent to stop early."""
        self._stop_event.set()


class PassthroughAgent(SimulatedAgent):
    """Agent that bypasses the rate limiter (for comparison runs).

    Instead of calling /consume, it just records all tokens as allowed
    with minimal latency.
    """

    async def run(self, duration_seconds: int, delay_seconds: float = 0.0) -> AgentMetrics:
        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)

        self.metrics = AgentMetrics(start_time=time.monotonic())
        avg_tokens = (self.request_size_min + self.request_size_max) / 2
        interval = self._compute_interval(avg_tokens)
        deadline = time.monotonic() + duration_seconds

        while time.monotonic() < deadline and not self._stop_event.is_set():
            tokens = self._random_request_size()
            self.metrics.tokens_sent += tokens
            self.metrics.requests_sent += 1
            self.metrics.tokens_allowed += tokens
            self.metrics.requests_allowed += 1
            self.metrics.latencies.append(0.001)

            elapsed = time.monotonic() - self.metrics.start_time
            self.metrics.consumption_timeline.append(
                (elapsed, self.metrics.tokens_allowed)
            )

            jittered = interval * random.uniform(0.8, 1.2)
            await asyncio.sleep(max(0.01, jittered))

        self.metrics.end_time = time.monotonic()
        return self.metrics
