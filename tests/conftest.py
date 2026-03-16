"""Test fixtures for token rate limiter."""

from __future__ import annotations

import pytest
import fakeredis.aioredis

from trl.config import BucketConfig
from trl.redis_backend import RedisBackend, CONSUME_SCRIPT, PEEK_SCRIPT
from trl.bucket import TokenBucket
from trl.limiter import RateLimiter
from trl.metrics import MetricsCollector


class FakeRedisBackend(RedisBackend):
    """RedisBackend using fakeredis for tests."""

    def __init__(self):
        super().__init__("redis://fake")

    async def connect(self):
        if self._redis is None:
            self._redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
            self._consume_sha = await self._redis.script_load(CONSUME_SCRIPT)
            self._peek_sha = await self._redis.script_load(PEEK_SCRIPT)
        return self._redis


@pytest.fixture
async def backend():
    b = FakeRedisBackend()
    await b.connect()
    yield b
    await b.close()


@pytest.fixture
async def bucket(backend):
    return TokenBucket(backend)


@pytest.fixture
def standard_config():
    return BucketConfig(max_tokens=100_000, burst_multiplier=1.5, tier="standard")


@pytest.fixture
def basic_config():
    return BucketConfig(max_tokens=50_000, burst_multiplier=1.2, tier="basic")


@pytest.fixture
async def limiter(backend):
    lim = RateLimiter(backend)
    lim._metrics = MetricsCollector(backend.redis)
    yield lim
