"""Token bucket algorithm backed by Redis Lua scripts."""

from __future__ import annotations

import time

from trl.config import BucketConfig
from trl.models import BucketState, ConsumeResult
from trl.redis_backend import RedisBackend


class TokenBucket:
    """Atomic token bucket backed by Redis Lua scripts.

    All state lives in Redis. Check-and-decrement is a single
    EVALSHA call — no race conditions under concurrent access.
    """

    def __init__(self, backend: RedisBackend):
        self._backend = backend

    @staticmethod
    def _bucket_key(tenant_id: str) -> str:
        return f"bucket:{tenant_id}"

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    async def consume(
        self, tenant_id: str, tokens: int, config: BucketConfig
    ) -> ConsumeResult:
        """Attempt to consume tokens. Returns result atomically."""
        result = await self._backend.redis.evalsha(
            self._backend.consume_sha,
            1,
            self._bucket_key(tenant_id),
            str(tokens),
            str(config.refill_rate),
            str(config.burst_capacity),
            str(self._now_ms()),
        )
        allowed = int(result[0]) == 1
        tokens_remaining = int(result[1])
        retry_after_ms = int(result[2]) if not allowed else None
        return ConsumeResult(
            allowed=allowed,
            tokens_remaining=tokens_remaining,
            retry_after_ms=retry_after_ms,
        )

    async def peek(self, tenant_id: str, config: BucketConfig) -> BucketState:
        """Read current bucket state without consuming."""
        result = await self._backend.redis.evalsha(
            self._backend.peek_sha,
            1,
            self._bucket_key(tenant_id),
            str(config.refill_rate),
            str(config.burst_capacity),
            str(self._now_ms()),
        )
        return BucketState(
            tokens=float(result[0]),
            last_refill=float(result[1]),
            request_count=int(result[2]),
            capacity=int(result[3]),
        )

    async def reset(self, tenant_id: str) -> None:
        """Delete bucket state, forcing re-initialization on next consume."""
        await self._backend.redis.delete(self._bucket_key(tenant_id))
