"""Unit tests for token bucket algorithm."""

from __future__ import annotations

import pytest

from trl.config import BucketConfig


@pytest.mark.asyncio
async def test_initial_consume_allowed(bucket, standard_config):
    """First consume should succeed — bucket starts at burst capacity."""
    result = await bucket.consume("tenant-1", 1000, standard_config)
    assert result.allowed is True
    assert result.retry_after_ms is None
    # burst_capacity = 100_000 * 1.5 = 150_000; after consuming 1000 → 149_000
    assert result.tokens_remaining == 149_000


@pytest.mark.asyncio
async def test_consume_until_exhausted(bucket, standard_config):
    """Consuming all tokens should deny the next request for a large amount."""
    # Drain the bucket
    result = await bucket.consume("tenant-2", 150_000, standard_config)
    assert result.allowed is True
    assert result.tokens_remaining == 0

    # Next request should be denied (request more than any micro-refill could cover)
    result = await bucket.consume("tenant-2", 10_000, standard_config)
    assert result.allowed is False
    assert result.retry_after_ms is not None
    assert result.retry_after_ms > 0


@pytest.mark.asyncio
async def test_different_tenants_isolated(bucket, standard_config):
    """Each tenant has its own bucket."""
    await bucket.consume("tenant-a", 140_000, standard_config)
    result_a = await bucket.consume("tenant-a", 20_000, standard_config)
    assert result_a.allowed is False

    # tenant-b should be unaffected
    result_b = await bucket.consume("tenant-b", 20_000, standard_config)
    assert result_b.allowed is True


@pytest.mark.asyncio
async def test_peek_does_not_consume(bucket, standard_config):
    """Peek should return state without consuming tokens."""
    state_before = await bucket.peek("tenant-peek", standard_config)
    _ = await bucket.peek("tenant-peek", standard_config)
    state_after = await bucket.peek("tenant-peek", standard_config)

    assert state_before.tokens == state_after.tokens


@pytest.mark.asyncio
async def test_reset_restores_bucket(bucket, standard_config):
    """Reset should restore bucket to initial state."""
    await bucket.consume("tenant-reset", 100_000, standard_config)
    await bucket.reset("tenant-reset")

    result = await bucket.consume("tenant-reset", 1000, standard_config)
    assert result.allowed is True
    # Should be back at burst capacity minus consumed
    assert result.tokens_remaining >= 149_000


@pytest.mark.asyncio
async def test_burst_capacity_respected(bucket):
    """Burst capacity should cap available tokens."""
    config = BucketConfig(max_tokens=10_000, burst_multiplier=2.0)
    # burst_capacity = 20_000
    result = await bucket.consume("tenant-burst", 20_000, config)
    assert result.allowed is True
    assert result.tokens_remaining == 0

    # Can't exceed burst even after theoretical refill time
    result = await bucket.consume("tenant-burst", 1, config)
    assert result.allowed is False


@pytest.mark.asyncio
async def test_retry_after_ms_calculation(bucket):
    """retry_after_ms should reflect time to refill deficit."""
    config = BucketConfig(max_tokens=6_000, burst_multiplier=1.0)
    # refill_rate = 6000/60 = 100 tokens/sec
    # Drain completely
    await bucket.consume("tenant-retry", 6_000, config)
    # Try to consume 100 tokens — need 100/100 = 1 second = 1000ms
    result = await bucket.consume("tenant-retry", 100, config)
    assert result.allowed is False
    assert result.retry_after_ms is not None
    assert 900 <= result.retry_after_ms <= 1100  # ~1000ms with tolerance


@pytest.mark.asyncio
async def test_basic_tier_config(bucket, basic_config):
    """Basic tier should have lower limits."""
    # burst_capacity = 50_000 * 1.2 = 60_000
    result = await bucket.consume("basic-tenant", 60_000, basic_config)
    assert result.allowed is True
    assert result.tokens_remaining == 0

    result = await bucket.consume("basic-tenant", 1, basic_config)
    assert result.allowed is False
