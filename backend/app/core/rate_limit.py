import time
from collections import defaultdict, deque
from uuid import uuid4

from fastapi import status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.exceptions import VaultRAGError

# Monotonic process-local epoch used by tests to isolate Redis keys cleanly
_epoch: int = 0
_fallback_buckets: dict[str, deque[float]] = defaultdict(deque)
_redis_client: Redis | None = None


def reset_rate_limiters() -> None:
    """Reset rate limiter state for test isolation."""
    global _epoch
    _epoch += 1
    _fallback_buckets.clear()


async def close_rate_limit_redis() -> None:
    """Close shared Redis client cleanly on app shutdown."""
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        if not settings.REDIS_URL.strip():
            raise RuntimeError("REDIS_URL is not configured")
        _redis_client = Redis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
    return _redis_client


def _enforce_memory_fallback(
    key: str, *, max_requests: int, window_seconds: int, detail: str
) -> None:
    now = time.monotonic()
    bucket = _fallback_buckets[key]
    while bucket and now - bucket[0] > window_seconds:
        bucket.popleft()
    if len(bucket) >= max_requests:
        raise VaultRAGError(
            detail=detail,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    bucket.append(now)


async def enforce_rate_limit(
    *,
    scope: str,
    identifier: str,
    max_requests: int,
    window_seconds: int = 60,
    detail: str = "Rate limit exceeded. Please try again shortly.",
) -> None:
    """Enforce a sliding-window rate limit via Redis ZSET with safe in-memory fallback."""
    settings = get_settings()
    redis_key = f"vaultrag:rl:{_epoch}:{scope}:{identifier}"
    if settings.SYNC_INGESTION or not settings.REDIS_URL.strip():
        _enforce_memory_fallback(
            redis_key,
            max_requests=max_requests,
            window_seconds=window_seconds,
            detail=detail,
        )
        return

    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - (window_seconds * 1000)
    member = f"{now_ms}:{uuid4().hex[:8]}"

    try:
        client = _get_redis()
        pipe = client.pipeline(transaction=True)
        pipe.zremrangebyscore(redis_key, "-inf", cutoff_ms)
        pipe.zcard(redis_key)
        pipe.zadd(redis_key, {member: now_ms})
        pipe.expire(redis_key, window_seconds + 5)
        results = await pipe.execute()
        current_count = int(results[1])
        if current_count >= max_requests:
            # Remove the speculative entry we just added above
            await client.zrem(redis_key, member)
            raise VaultRAGError(
                detail=detail,
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            )
    except VaultRAGError:
        raise
    except (RedisError, OSError, RuntimeError, ValueError):
        _enforce_memory_fallback(
            redis_key,
            max_requests=max_requests,
            window_seconds=window_seconds,
            detail=detail,
        )
