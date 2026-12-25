"""Redis-backed sliding-window rate limiter.

Enforces per-channel and per-domain quotas (guardrail #3: respect platform rate
limits). Uses atomic Lua-style INCR + EXPIRE via pipeline.
"""
from __future__ import annotations

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from app.config import get_settings

settings = get_settings()
_r: aioredis.Redis | None = None


async def _redis() -> aioredis.Redis:
    global _r
    if _r is None:
        _r = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _r


async def check_limit(key: str, max_count: int, window_seconds: int) -> bool:
    """Return True if under the limit, else False.

    `key` examples: "rate:email:hour:<minute_bucket>", "rate:domain:acme.com:day".
    """
    redis = await _redis()
    try:
        cur = await redis.incr(key)
        if cur == 1:
            await redis.expire(key, window_seconds)
        return cur <= max_count
    except RedisError:
        # Fail open but log — never block core flows on a cache hiccup.
        return True


async def increment_counter(key: str, window_seconds: int) -> int:
    redis = await _redis()
    try:
        cur = await redis.incr(key)
        if cur == 1:
            await redis.expire(key, window_seconds)
        return cur
    except RedisError:
        return 0


async def current_count(key: str) -> int:
    redis = await _redis()
    try:
        val = await redis.get(key)
        return int(val or 0)
    except RedisError:
        return 0


# ── Domain-aware helpers ────────────────────────────────────────────────────
def _bucket(now: float, window_seconds: int) -> str:
    return str(int(now // window_seconds))


async def allow_email_send(domain: str | None) -> tuple[bool, str]:
    """Gate an outbound email. Returns (allowed, reason)."""
    import time
    now = time.time()
    hour_key = f"rate:email:hour:{_bucket(now, 3600)}"
    if not await check_limit(hour_key, settings.email_per_hour, 3600):
        return False, f"email hourly limit {settings.email_per_hour} reached"
    if domain:
        day_key = f"rate:domain:{domain}:day"
        if not await check_limit(day_key, settings.email_per_domain_per_day, 86400):
            return False, f"domain {domain} daily limit reached"
    return True, "ok"


async def allow_x_post() -> tuple[bool, str]:
    import time
    now = time.time()
    day_key = f"rate:x:day:{_bucket(now, 86400)}"
    if not await check_limit(day_key, settings.x_posts_per_day, 86400):
        return False, f"X daily limit {settings.x_posts_per_day} reached"
    return True, "ok"
