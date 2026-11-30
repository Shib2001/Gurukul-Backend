import json
from typing import Any

from redis.asyncio import Redis

from gurukul_be.core.config import get_settings


def create_redis_client() -> Redis:
    return Redis.from_url(get_settings().REDIS_URL, decode_responses=True)


async def get_cached_json(redis: Redis, key: str) -> dict[str, Any] | None:
    value = await redis.get(key)
    if value is None:
        return None
    result = json.loads(value)
    return result if isinstance(result, dict) else None


async def set_cached_json(redis: Redis, key: str, value: dict[str, Any], ttl_seconds: int) -> None:
    await redis.set(key, json.dumps(value), ex=ttl_seconds)
