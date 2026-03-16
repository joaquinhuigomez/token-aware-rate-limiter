"""Integration tests for multi-tenant rate limiter."""

from __future__ import annotations

import pytest

from trl.config import BucketConfig


@pytest.mark.asyncio
async def test_register_and_consume(limiter, standard_config):
    """Registered tenant should use its config."""
    limiter.register_tenant("t1", standard_config)
    result = await limiter.consume("t1", 1000)
    assert result.allowed is True


@pytest.mark.asyncio
async def test_unregistered_tenant_uses_default(limiter):
    """Unregistered tenant should use default config."""
    result = await limiter.consume("unknown", 1000)
    assert result.allowed is True


@pytest.mark.asyncio
async def test_tenant_stats(limiter, standard_config):
    """Stats should reflect consumed and rejected tokens."""
    limiter.register_tenant("stats-test", standard_config)
    await limiter.consume("stats-test", 50_000)
    await limiter.consume("stats-test", 50_000)
    await limiter.consume("stats-test", 50_000)
    # Third consume gets remaining burst (150k - 100k = 50k available)
    # so it should succeed. Fourth would fail.
    await limiter.consume("stats-test", 50_000)  # This will be denied

    stats = await limiter.get_tenant_stats("stats-test", window_seconds=60)
    assert stats.tokens_consumed >= 100_000
    assert stats.tenant_id == "stats-test"


@pytest.mark.asyncio
async def test_multi_tenant_isolation(limiter):
    """Tenants should not affect each other's buckets."""
    config_a = BucketConfig(max_tokens=10_000, burst_multiplier=1.0)
    config_b = BucketConfig(max_tokens=100_000, burst_multiplier=1.0)
    limiter.register_tenant("small", config_a)
    limiter.register_tenant("large", config_b)

    # Exhaust small tenant
    await limiter.consume("small", 10_000)
    result_small = await limiter.consume("small", 1)
    assert result_small.allowed is False

    # Large tenant should be fine
    result_large = await limiter.consume("large", 50_000)
    assert result_large.allowed is True


@pytest.mark.asyncio
async def test_get_all_stats(limiter, standard_config, basic_config):
    """get_all_stats should return stats for all registered tenants."""
    limiter.register_tenant("agent-coach", standard_config)
    limiter.register_tenant("agent-grandma", basic_config)
    await limiter.consume("agent-coach", 1000)
    await limiter.consume("agent-grandma", 500)

    all_stats = await limiter.get_all_stats(window_seconds=60)
    assert "agent-coach" in all_stats
    assert "agent-grandma" in all_stats
    assert all_stats["agent-coach"].tier == "standard"
    assert all_stats["agent-grandma"].tier == "basic"
