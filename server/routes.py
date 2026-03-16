"""FastAPI routes for the rate limiter API."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket
from fastapi.responses import PlainTextResponse

from trl.config import BucketConfig
from trl.limiter import RateLimiter
from trl.models import ConsumeRequest, ConsumeResponse, TenantConfigUpdate

from server.ws import dashboard_feed

router = APIRouter()

# Limiter instance — set by app.py at startup
_limiter: RateLimiter | None = None


def set_limiter(limiter: RateLimiter) -> None:
    global _limiter
    _limiter = limiter


def get_limiter() -> RateLimiter:
    if _limiter is None:
        raise RuntimeError("Limiter not initialized")
    return _limiter


@router.post("/consume", response_model=ConsumeResponse)
async def consume(req: ConsumeRequest) -> ConsumeResponse:
    limiter = get_limiter()
    result = await limiter.consume(req.tenant_id, req.tokens)
    return ConsumeResponse(
        allowed=result.allowed,
        tokens_remaining=result.tokens_remaining,
        retry_after_ms=result.retry_after_ms,
    )


@router.get("/tenants")
async def list_tenants():
    limiter = get_limiter()
    stats = await limiter.get_all_stats(window_seconds=60)
    return {
        tid: {
            "tokens_consumed": s.tokens_consumed,
            "tokens_rejected": s.tokens_rejected,
            "requests_total": s.requests_total,
            "requests_rejected": s.requests_rejected,
            "bucket_utilization": round(s.current_bucket_level, 3),
            "tier": s.tier,
        }
        for tid, s in stats.items()
    }


@router.get("/tenants/{tenant_id}/stats")
async def tenant_stats(tenant_id: str, window: int = 300):
    limiter = get_limiter()
    s = await limiter.get_tenant_stats(tenant_id, window)
    config = limiter.get_config(tenant_id)
    return {
        "tenant_id": s.tenant_id,
        "tokens_consumed": s.tokens_consumed,
        "tokens_rejected": s.tokens_rejected,
        "requests_total": s.requests_total,
        "requests_rejected": s.requests_rejected,
        "bucket_utilization": round(s.current_bucket_level, 3),
        "tier": s.tier,
        "config": {
            "max_tokens": config.max_tokens,
            "burst_capacity": config.burst_capacity,
            "refill_rate": round(config.refill_rate, 1),
        },
    }


@router.put("/tenants/{tenant_id}/config")
async def update_config(tenant_id: str, update: TenantConfigUpdate):
    limiter = get_limiter()
    current = limiter.get_config(tenant_id)
    new_config = BucketConfig(
        max_tokens=update.max_tokens or current.max_tokens,
        burst_multiplier=update.burst_multiplier or current.burst_multiplier,
        max_requests=update.max_requests if update.max_requests is not None else current.max_requests,
        tier=update.tier or current.tier,
    )
    limiter.register_tenant(tenant_id, new_config)
    return {"status": "updated", "tenant_id": tenant_id}


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics():
    limiter = get_limiter()
    return await limiter.metrics.prometheus_exposition(limiter.tenant_ids)


@router.get("/health")
async def health():
    limiter = get_limiter()
    try:
        await limiter._backend.redis.ping()
        return {"status": "healthy", "redis": "connected"}
    except Exception as e:
        return {"status": "unhealthy", "redis": str(e)}


@router.websocket("/ws/dashboard")
async def ws_dashboard(websocket: WebSocket):
    await dashboard_feed(websocket, get_limiter())
