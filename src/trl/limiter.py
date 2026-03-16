"""Multi-tenant rate limiter orchestrator."""

from __future__ import annotations

import asyncio

from trl.bucket import TokenBucket
from trl.config import BucketConfig
from trl.metrics import MetricsCollector
from trl.models import ConsumeResult, TenantStats
from trl.redis_backend import RedisBackend


class RateLimiter:
    """Multi-tenant rate limiter. Main entry point for the library."""

    def __init__(self, backend: RedisBackend, default_config: BucketConfig | None = None):
        self._backend = backend
        self._bucket = TokenBucket(backend)
        self._configs: dict[str, BucketConfig] = {}
        self._default = default_config or BucketConfig(max_tokens=100_000)
        self._metrics: MetricsCollector | None = None

    async def initialize(self) -> None:
        """Connect to Redis and set up metrics collector."""
        redis = await self._backend.connect()
        self._metrics = MetricsCollector(redis)

    @property
    def metrics(self) -> MetricsCollector:
        if self._metrics is None:
            raise RuntimeError("RateLimiter not initialized. Call initialize() first.")
        return self._metrics

    def register_tenant(self, tenant_id: str, config: BucketConfig) -> None:
        """Register or update a tenant's rate limit configuration."""
        self._configs[tenant_id] = config

    def get_config(self, tenant_id: str) -> BucketConfig:
        return self._configs.get(tenant_id, self._default)

    @property
    def tenant_ids(self) -> list[str]:
        return list(self._configs.keys())

    async def consume(self, tenant_id: str, tokens: int) -> ConsumeResult:
        """Attempt to consume tokens for a tenant."""
        config = self.get_config(tenant_id)
        result = await self._bucket.consume(tenant_id, tokens, config)
        if result.allowed:
            await self.metrics.record_consume(tenant_id, tokens)
        else:
            await self.metrics.record_reject(tenant_id, tokens)
        return result

    async def get_tenant_stats(
        self, tenant_id: str, window_seconds: int = 300
    ) -> TenantStats:
        """Get stats for a single tenant."""
        config = self.get_config(tenant_id)
        state = await self._bucket.peek(tenant_id, config)
        consumed_tokens, consumed_count = await self.metrics.get_consumed(
            tenant_id, window_seconds
        )
        rejected_tokens, rejected_count = await self.metrics.get_rejected(
            tenant_id, window_seconds
        )
        return TenantStats(
            tenant_id=tenant_id,
            tokens_consumed=consumed_tokens,
            tokens_rejected=rejected_tokens,
            requests_total=consumed_count + rejected_count,
            requests_rejected=rejected_count,
            current_bucket_level=state.utilization,
            tier=config.tier,
        )

    async def get_all_stats(
        self, window_seconds: int = 300
    ) -> dict[str, TenantStats]:
        """Get stats for all registered tenants."""
        tasks = {
            tid: self.get_tenant_stats(tid, window_seconds)
            for tid in self._configs
        }
        results = {}
        for tid, coro in tasks.items():
            results[tid] = await coro
        return results

    async def close(self) -> None:
        await self._backend.close()

    def consume_sync(self, tenant_id: str, tokens: int) -> ConsumeResult:
        """Synchronous wrapper for consume()."""
        return asyncio.get_event_loop().run_until_complete(
            self.consume(tenant_id, tokens)
        )
