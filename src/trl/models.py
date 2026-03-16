"""Pydantic models for API requests and responses."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field


class ConsumeRequest(BaseModel):
    tenant_id: str
    tokens: int = Field(gt=0)


@dataclass
class ConsumeResult:
    allowed: bool
    tokens_remaining: int
    retry_after_ms: int | None = None


@dataclass
class BucketState:
    tokens: float
    last_refill: float
    request_count: int
    capacity: int  # burst_capacity for utilization calc

    @property
    def utilization(self) -> float:
        return 1.0 - (self.tokens / self.capacity) if self.capacity > 0 else 1.0


@dataclass
class TenantStats:
    tenant_id: str
    tokens_consumed: int
    tokens_rejected: int
    requests_total: int
    requests_rejected: int
    current_bucket_level: float  # 0.0–1.0 utilization
    tier: str = "standard"


class TenantConfigUpdate(BaseModel):
    max_tokens: int | None = None
    burst_multiplier: float | None = None
    max_requests: int | None = None
    tier: str | None = None


class ConsumeResponse(BaseModel):
    allowed: bool
    tokens_remaining: int
    retry_after_ms: int | None = None
