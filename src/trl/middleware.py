"""FastAPI middleware for automatic rate limiting."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from trl.limiter import RateLimiter


def default_token_estimator(body: bytes) -> int:
    """Estimate tokens from request body using chars/4 heuristic."""
    try:
        data = json.loads(body)
        if "messages" in data:
            text = " ".join(
                m.get("content", "") for m in data["messages"] if isinstance(m, dict)
            )
            return max(1, len(text) // 4)
        return max(1, len(body) // 4)
    except (json.JSONDecodeError, TypeError):
        return max(1, len(body) // 4)


class TokenRateLimitMiddleware(BaseHTTPMiddleware):
    """Drop-in middleware. Reads X-Tenant-ID header, estimates tokens from request body."""

    def __init__(
        self,
        app: Any,
        limiter: RateLimiter,
        token_estimator: Callable[[bytes], int] = default_token_estimator,
        tenant_header: str = "X-Tenant-ID",
    ):
        super().__init__(app)
        self.limiter = limiter
        self.token_estimator = token_estimator
        self.tenant_header = tenant_header

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        tenant_id = request.headers.get(self.tenant_header)
        if not tenant_id:
            return await call_next(request)

        body = await request.body()
        tokens = self.token_estimator(body)
        result = await self.limiter.consume(tenant_id, tokens)

        if not result.allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "error": "rate_limit_exceeded",
                    "retry_after_ms": result.retry_after_ms,
                    "tokens_remaining": result.tokens_remaining,
                },
                headers={"Retry-After": str((result.retry_after_ms or 1000) / 1000)},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Remaining-Tokens"] = str(result.tokens_remaining)
        return response
