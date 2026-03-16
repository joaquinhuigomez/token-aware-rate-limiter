"""Configuration models for token rate limiter."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic_settings import BaseSettings


@dataclass
class BucketConfig:
    """Per-tenant token bucket configuration."""

    max_tokens: int  # TPM ceiling
    burst_multiplier: float = 1.5  # burst_capacity = max_tokens * burst_multiplier
    max_requests: int | None = None  # optional RPM limit
    tier: str = "standard"

    @property
    def refill_rate(self) -> float:
        """Tokens per second (TPM / 60)."""
        return self.max_tokens / 60.0

    @property
    def burst_capacity(self) -> int:
        """Maximum tokens including burst allowance."""
        return int(self.max_tokens * self.burst_multiplier)


TIER_PRESETS: dict[str, BucketConfig] = {
    "free": BucketConfig(max_tokens=10_000, burst_multiplier=1.2, tier="free"),
    "basic": BucketConfig(max_tokens=50_000, burst_multiplier=1.2, tier="basic"),
    "standard": BucketConfig(max_tokens=100_000, burst_multiplier=1.5, tier="standard"),
    "premium": BucketConfig(max_tokens=500_000, burst_multiplier=2.0, tier="premium"),
    "enterprise": BucketConfig(max_tokens=2_000_000, burst_multiplier=2.0, tier="enterprise"),
}


class Settings(BaseSettings):
    """Application settings from environment."""

    redis_url: str = "redis://localhost:6379/0"
    default_tpm: int = 100_000
    burst_multiplier: float = 1.5
    host: str = "0.0.0.0"
    port: int = 8000
    metrics_window_seconds: int = 300
    metrics_retention_seconds: int = 3600

    model_config = {"env_prefix": "", "env_file": ".env"}
