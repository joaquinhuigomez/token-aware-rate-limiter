"""API endpoint tests using TestClient."""

from __future__ import annotations

import pytest
from httpx import AsyncClient, ASGITransport

from trl.config import BucketConfig
from trl.limiter import RateLimiter
from trl.metrics import MetricsCollector

from tests.conftest import FakeRedisBackend
from server.routes import set_limiter, router

from fastapi import FastAPI


@pytest.fixture
async def app():
    backend = FakeRedisBackend()
    await backend.connect()
    limiter = RateLimiter(backend)
    limiter._metrics = MetricsCollector(backend.redis)
    limiter.register_tenant("test-tenant", BucketConfig(max_tokens=100_000, tier="standard"))
    set_limiter(limiter)

    test_app = FastAPI()
    test_app.include_router(router)
    yield test_app
    await backend.close()


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_consume_allowed(client):
    resp = await client.post("/consume", json={"tenant_id": "test-tenant", "tokens": 1000})
    assert resp.status_code == 200
    data = resp.json()
    assert data["allowed"] is True
    assert data["tokens_remaining"] > 0


@pytest.mark.asyncio
async def test_consume_denied(client):
    # Exhaust the bucket
    await client.post("/consume", json={"tenant_id": "test-tenant", "tokens": 150_000})
    # Request more than micro-refill can cover
    resp = await client.post("/consume", json={"tenant_id": "test-tenant", "tokens": 10_000})
    assert resp.status_code == 200
    data = resp.json()
    assert data["allowed"] is False
    assert data["retry_after_ms"] is not None


@pytest.mark.asyncio
async def test_list_tenants(client):
    resp = await client.get("/tenants")
    assert resp.status_code == 200
    data = resp.json()
    assert "test-tenant" in data


@pytest.mark.asyncio
async def test_tenant_stats(client):
    await client.post("/consume", json={"tenant_id": "test-tenant", "tokens": 5000})
    resp = await client.get("/tenants/test-tenant/stats")
    assert resp.status_code == 200
    data = resp.json()
    assert data["tenant_id"] == "test-tenant"
    assert data["tokens_consumed"] >= 5000


@pytest.mark.asyncio
async def test_update_config(client):
    resp = await client.put(
        "/tenants/test-tenant/config",
        json={"max_tokens": 200_000, "tier": "premium"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "updated"


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


@pytest.mark.asyncio
async def test_metrics_endpoint(client):
    await client.post("/consume", json={"tenant_id": "test-tenant", "tokens": 100})
    resp = await client.get("/metrics")
    assert resp.status_code == 200
    assert "trl_tokens_consumed_total" in resp.text
