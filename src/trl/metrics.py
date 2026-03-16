"""Metrics collection — sorted sets for time-windowed queries + Prometheus exposition."""

from __future__ import annotations

import time

import redis.asyncio as aioredis


class MetricsCollector:
    """Records consume/reject events in Redis sorted sets for dashboard queries."""

    def __init__(self, redis: aioredis.Redis, retention_seconds: int = 3600):
        self._redis = redis
        self._retention = retention_seconds

    async def record_consume(self, tenant_id: str, tokens: int) -> None:
        now = time.time()
        key = f"metrics:{tenant_id}:consumed"
        await self._redis.zadd(key, {f"{now}:{tokens}": now})

    async def record_reject(self, tenant_id: str, tokens: int) -> None:
        now = time.time()
        key = f"metrics:{tenant_id}:rejected"
        await self._redis.zadd(key, {f"{now}:{tokens}": now})

    async def get_consumed(self, tenant_id: str, window_seconds: int = 300) -> tuple[int, int]:
        """Returns (total_tokens, request_count) in window."""
        return await self._windowed_sum(f"metrics:{tenant_id}:consumed", window_seconds)

    async def get_rejected(self, tenant_id: str, window_seconds: int = 300) -> tuple[int, int]:
        """Returns (total_tokens, request_count) in window."""
        return await self._windowed_sum(f"metrics:{tenant_id}:rejected", window_seconds)

    async def _windowed_sum(self, key: str, window_seconds: int) -> tuple[int, int]:
        now = time.time()
        start = now - window_seconds
        entries = await self._redis.zrangebyscore(key, start, now)
        total_tokens = 0
        count = 0
        for entry in entries:
            parts = entry.split(":")
            if len(parts) >= 2:
                total_tokens += int(float(parts[1]))
                count += 1
        return total_tokens, count

    async def trim_old(self, tenant_id: str) -> None:
        """Remove entries older than retention period."""
        cutoff = time.time() - self._retention
        for suffix in ("consumed", "rejected"):
            key = f"metrics:{tenant_id}:{suffix}"
            await self._redis.zremrangebyscore(key, "-inf", cutoff)

    async def prometheus_exposition(self, tenant_ids: list[str], window: int = 60) -> str:
        """Generate Prometheus text exposition format."""
        lines = [
            "# HELP trl_tokens_consumed_total Tokens consumed in window",
            "# TYPE trl_tokens_consumed_total gauge",
        ]
        for tid in tenant_ids:
            consumed_tokens, consumed_count = await self.get_consumed(tid, window)
            rejected_tokens, rejected_count = await self.get_rejected(tid, window)
            lines.append(f'trl_tokens_consumed_total{{tenant="{tid}"}} {consumed_tokens}')
            lines.append(f'trl_requests_total{{tenant="{tid}"}} {consumed_count}')
            lines.append(f'trl_tokens_rejected_total{{tenant="{tid}"}} {rejected_tokens}')
            lines.append(f'trl_requests_rejected_total{{tenant="{tid}"}} {rejected_count}')
        lines.append("")
        return "\n".join(lines)
