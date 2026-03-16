"""FastAPI application assembly."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from trl.config import BucketConfig, Settings
from trl.limiter import RateLimiter
from trl.redis_backend import RedisBackend

from server.routes import router, set_limiter

settings = Settings()


def _load_tenant_configs(limiter: RateLimiter) -> None:
    """Load tenant configs from YAML if TRL_CONFIG env var is set."""
    config_path = os.environ.get("TRL_CONFIG")
    if not config_path or not Path(config_path).exists():
        return
    with open(config_path) as f:
        data = yaml.safe_load(f)
    for tenant_id, cfg in (data.get("tenants") or {}).items():
        limiter.register_tenant(
            tenant_id,
            BucketConfig(
                max_tokens=cfg.get("max_tokens", settings.default_tpm),
                burst_multiplier=cfg.get("burst_multiplier", settings.burst_multiplier),
                max_requests=cfg.get("max_requests"),
                tier=cfg.get("tier", "standard"),
            ),
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    backend = RedisBackend(settings.redis_url)
    default_config = BucketConfig(
        max_tokens=settings.default_tpm,
        burst_multiplier=settings.burst_multiplier,
    )
    limiter = RateLimiter(backend, default_config)
    await limiter.initialize()
    _load_tenant_configs(limiter)
    set_limiter(limiter)
    yield
    await limiter.close()


app = FastAPI(
    title="Token Rate Limiter",
    version="0.1.0",
    description="Token-aware rate limiting for LLM APIs",
    lifespan=lifespan,
)

app.include_router(router)

# Serve dashboard static files
dashboard_dir = Path(__file__).parent.parent / "dashboard"
if dashboard_dir.exists():
    app.mount("/dashboard", StaticFiles(directory=str(dashboard_dir), html=True), name="dashboard")
