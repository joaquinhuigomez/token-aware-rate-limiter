"""Redis connection and Lua script management."""

from __future__ import annotations

import redis.asyncio as aioredis

# Lua script for atomic token bucket consume.
# Keys: bucket:{tenant_id}
# Args: tokens_requested, refill_rate, burst_capacity, current_time_ms
CONSUME_SCRIPT = """
local key = KEYS[1]
local requested = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local burst_capacity = tonumber(ARGV[3])
local now = tonumber(ARGV[4])

-- Get current state or initialize
local tokens = tonumber(redis.call('HGET', key, 'tokens'))
local last_refill = tonumber(redis.call('HGET', key, 'last_refill'))
local request_count = tonumber(redis.call('HGET', key, 'request_count')) or 0

if tokens == nil or last_refill == nil then
    -- Initialize bucket at full burst capacity
    tokens = burst_capacity
    last_refill = now
    request_count = 0
end

-- Refill tokens based on elapsed time
local elapsed_ms = now - last_refill
local elapsed_s = elapsed_ms / 1000.0
local refilled = tokens + (elapsed_s * refill_rate)
tokens = math.min(burst_capacity, refilled)

-- Try to consume
if tokens >= requested then
    tokens = tokens - requested
    request_count = request_count + 1
    redis.call('HSET', key, 'tokens', tostring(tokens),
               'last_refill', tostring(now),
               'request_count', tostring(request_count))
    return {1, tostring(math.floor(tokens)), 0}
else
    -- Denied — calculate retry delay
    local deficit = requested - tokens
    local retry_ms = math.ceil((deficit / refill_rate) * 1000)
    -- Update last_refill so tokens aren't double-counted
    redis.call('HSET', key, 'tokens', tostring(tokens),
               'last_refill', tostring(now))
    return {0, tostring(math.floor(tokens)), retry_ms}
end
"""

# Lua script for peek (read without consuming)
PEEK_SCRIPT = """
local key = KEYS[1]
local refill_rate = tonumber(ARGV[1])
local burst_capacity = tonumber(ARGV[2])
local now = tonumber(ARGV[3])

local tokens = tonumber(redis.call('HGET', key, 'tokens'))
local last_refill = tonumber(redis.call('HGET', key, 'last_refill'))
local request_count = tonumber(redis.call('HGET', key, 'request_count')) or 0

if tokens == nil or last_refill == nil then
    return {tostring(burst_capacity), tostring(now), 0, burst_capacity}
end

local elapsed_ms = now - last_refill
local elapsed_s = elapsed_ms / 1000.0
local refilled = tokens + (elapsed_s * refill_rate)
tokens = math.min(burst_capacity, refilled)

return {tostring(math.floor(tokens)), tostring(last_refill), request_count, burst_capacity}
"""


class RedisBackend:
    """Manages Redis connection and registered Lua scripts."""

    def __init__(self, redis_url: str = "redis://localhost:6379/0"):
        self.redis_url = redis_url
        self._redis: aioredis.Redis | None = None
        self._consume_sha: str | None = None
        self._peek_sha: str | None = None

    async def connect(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(
                self.redis_url, decode_responses=True
            )
            # Register Lua scripts
            self._consume_sha = await self._redis.script_load(CONSUME_SCRIPT)
            self._peek_sha = await self._redis.script_load(PEEK_SCRIPT)
        return self._redis

    async def close(self) -> None:
        if self._redis:
            await self._redis.aclose()
            self._redis = None

    @property
    def redis(self) -> aioredis.Redis:
        if self._redis is None:
            raise RuntimeError("RedisBackend not connected. Call connect() first.")
        return self._redis

    @property
    def consume_sha(self) -> str:
        if self._consume_sha is None:
            raise RuntimeError("RedisBackend not connected. Call connect() first.")
        return self._consume_sha

    @property
    def peek_sha(self) -> str:
        if self._peek_sha is None:
            raise RuntimeError("RedisBackend not connected. Call connect() first.")
        return self._peek_sha
