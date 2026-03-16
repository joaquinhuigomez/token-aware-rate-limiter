#!/usr/bin/env python3
"""Pre-populate Redis with tenant configs from a YAML file.

Usage:
    python3 scripts/seed_redis.py configs/openclaw_4agents.yaml
    python3 scripts/seed_redis.py configs/stress.yaml --redis-url redis://localhost:6379/0
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import yaml

# Add project root to path so we can import trl
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from trl.config import BucketConfig
from trl.redis_backend import RedisBackend


async def seed(config_path: str, redis_url: str) -> None:
    """Load tenant configs from YAML and write them to Redis."""
    with open(config_path) as f:
        data = yaml.safe_load(f)

    tenants = data.get("tenants", {})
    if not tenants:
        print(f"No tenants found in {config_path}")
        return

    backend = RedisBackend(redis_url)
    redis = await backend.connect()

    print(f"Seeding {len(tenants)} tenants into Redis ({redis_url})...")

    for tenant_id, cfg in tenants.items():
        config = BucketConfig(
            max_tokens=cfg.get("max_tokens", 100_000),
            burst_multiplier=cfg.get("burst_multiplier", 1.5),
            max_requests=cfg.get("max_requests"),
            tier=cfg.get("tier", "standard"),
        )
        # Store config as JSON hash
        config_data = {
            "max_tokens": config.max_tokens,
            "burst_multiplier": config.burst_multiplier,
            "burst_capacity": config.burst_capacity,
            "refill_rate": config.refill_rate,
            "tier": config.tier,
        }
        if config.max_requests is not None:
            config_data["max_requests"] = config.max_requests

        key = f"trl:config:{tenant_id}"
        await redis.hset(key, mapping={k: str(v) for k, v in config_data.items()})

        # Initialize bucket state
        bucket_key = f"trl:bucket:{tenant_id}"
        bucket_state = {
            "tokens": str(config.burst_capacity),
            "last_refill": "0",
            "request_count": "0",
        }
        await redis.hset(bucket_key, mapping=bucket_state)

        print(f"  {tenant_id}: {config.tier} tier, {config.max_tokens:,} TPM, "
              f"{config.burst_multiplier}x burst")

    await backend.close()
    print("Done.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Redis with tenant configs")
    parser.add_argument("config", help="Path to tenant config YAML file")
    parser.add_argument(
        "--redis-url",
        default="redis://localhost:6379/0",
        help="Redis connection URL (default: redis://localhost:6379/0)",
    )
    args = parser.parse_args()

    if not Path(args.config).exists():
        print(f"ERROR: Config file not found: {args.config}")
        sys.exit(1)

    asyncio.run(seed(args.config, args.redis_url))


if __name__ == "__main__":
    main()
