"""WebSocket feed for real-time dashboard updates."""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import WebSocket, WebSocketDisconnect

from trl.limiter import RateLimiter


def _jains_fairness(values: list[float]) -> float:
    """Compute Jain's fairness index."""
    if not values or all(v == 0 for v in values):
        return 1.0
    n = len(values)
    sum_x = sum(values)
    sum_x2 = sum(v * v for v in values)
    if sum_x2 == 0:
        return 1.0
    return (sum_x ** 2) / (n * sum_x2)


async def dashboard_feed(websocket: WebSocket, limiter: RateLimiter) -> None:
    """Push stats to dashboard every second."""
    await websocket.accept()
    try:
        while True:
            stats = await limiter.get_all_stats(window_seconds=60)
            tenants_data = {}
            utilizations = []
            for tid, s in stats.items():
                config = limiter.get_config(tid)
                actual_ratio = s.tokens_consumed / config.max_tokens if config.max_tokens > 0 else 0
                utilizations.append(actual_ratio)
                tenants_data[tid] = {
                    "bucket_level": round(1.0 - s.current_bucket_level, 3),
                    "tokens_consumed_1m": s.tokens_consumed,
                    "tokens_rejected_1m": s.tokens_rejected,
                    "requests_1m": s.requests_total,
                    "requests_rejected_1m": s.requests_rejected,
                    "tier": s.tier,
                    "max_tokens": config.max_tokens,
                }

            payload = {
                "timestamp": time.time(),
                "tenants": tenants_data,
                "global": {
                    "total_tpm": sum(t["tokens_consumed_1m"] for t in tenants_data.values()),
                    "total_rejections_1m": sum(
                        t["requests_rejected_1m"] for t in tenants_data.values()
                    ),
                    "fairness_index": round(_jains_fairness(utilizations), 3),
                    "active_tenants": len(tenants_data),
                },
            }
            await websocket.send_text(json.dumps(payload))
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        pass
    except Exception:
        await websocket.close()
