"""Fairness tests — statistical assertions on multi-tenant behavior."""

from __future__ import annotations

import pytest

from trl.config import BucketConfig


def jains_fairness(values: list[float]) -> float:
    """Compute Jain's fairness index."""
    if not values or all(v == 0 for v in values):
        return 1.0
    n = len(values)
    sum_x = sum(values)
    sum_x2 = sum(v * v for v in values)
    if sum_x2 == 0:
        return 1.0
    return (sum_x ** 2) / (n * sum_x2)


def test_jains_fairness_perfect():
    assert jains_fairness([1.0, 1.0, 1.0, 1.0]) == 1.0


def test_jains_fairness_unfair():
    # One tenant gets everything, others get nothing
    j = jains_fairness([1.0, 0.0, 0.0, 0.0])
    assert j == 0.25


def test_jains_fairness_moderate():
    j = jains_fairness([0.8, 0.9, 0.7, 0.85])
    assert j > 0.95


@pytest.mark.asyncio
async def test_equal_tenants_fair_distribution(limiter):
    """Four equal tenants consuming at same rate should have high fairness."""
    config = BucketConfig(max_tokens=10_000, burst_multiplier=1.0)
    tenants = ["t1", "t2", "t3", "t4"]
    for t in tenants:
        limiter.register_tenant(t, config)

    # Each tenant consumes 5000 tokens (50% of allocation)
    consumed = {}
    for t in tenants:
        result = await limiter.consume(t, 5000)
        consumed[t] = 5000 if result.allowed else 0

    ratios = [consumed[t] / config.max_tokens for t in tenants]
    assert jains_fairness(ratios) == 1.0


@pytest.mark.asyncio
async def test_hogging_tenant_gets_rejected(limiter):
    """A tenant trying to consume 3x allocation should be rejected, others unaffected."""
    config = BucketConfig(max_tokens=10_000, burst_multiplier=1.0)
    tenants = ["hog", "normal1", "normal2", "normal3"]
    for t in tenants:
        limiter.register_tenant(t, config)

    # Hog tries to consume 3x
    r1 = await limiter.consume("hog", 10_000)
    assert r1.allowed is True
    r2 = await limiter.consume("hog", 10_000)
    assert r2.allowed is False  # Denied — over limit

    # Normal tenants should be fine
    for t in ["normal1", "normal2", "normal3"]:
        result = await limiter.consume(t, 5000)
        assert result.allowed is True, f"{t} should not be affected by hog"
