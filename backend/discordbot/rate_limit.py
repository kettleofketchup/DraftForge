"""Global Discord REST token bucket, shared by utils and the celery-safe clients.

Keep imports limited to `redis`, `requests`, `time`, `django.conf.settings`,
`common.redis_keys` and `telemetry.logging`.
"""

import time as _time

import redis as _redis
import requests
from django.conf import settings

from common.redis_keys import namespaced_key
from telemetry.logging import get_logger

log = get_logger(__name__)


class DiscordRateLimitTimeout(requests.RequestException, RuntimeError):
    """No rate-limit token within max_wait; a RequestException so callers treat it as a failed send."""


_REDIS_HOST = getattr(settings, "REDIS_HOST", "redis")
redis_client = _redis.Redis(host=_REDIS_HOST, port=6379, db=2, socket_timeout=2)

_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local burst = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local bucket = redis.call('hmget', key, 'tokens', 'last_refill')
local tokens = tonumber(bucket[1])
local last_refill = tonumber(bucket[2])
if tokens == nil then
    tokens = burst
    last_refill = now
end
local elapsed = now - last_refill
tokens = math.min(burst, tokens + elapsed * rate)
if tokens >= 1 then
    tokens = tokens - 1
    redis.call('hmset', key, 'tokens', tokens, 'last_refill', now)
    redis.call('expire', key, 10)
    return 1
else
    redis.call('hmset', key, 'tokens', tokens, 'last_refill', now)
    redis.call('expire', key, 10)
    return 0
end
"""
_RATE_LIMIT_KEY = "discord:rate_limit:global"


def rate_limit_key() -> str:
    return namespaced_key(_RATE_LIMIT_KEY)


def _acquire_rate_limit_token(max_wait: float = 10.0) -> bool:
    """Acquire a token from the Redis rate limit bucket.

    Blocks up to max_wait seconds waiting for a token. Falls back to allowing
    the request if Redis is unavailable.

    Raises DiscordRateLimitTimeout if no token is acquired within max_wait.
    """
    rate = getattr(settings, "DISCORD_RATE_LIMIT", 40)
    burst = getattr(settings, "DISCORD_RATE_LIMIT_BURST", 40)
    deadline = _time.monotonic() + max_wait
    while True:
        try:
            result = redis_client.eval(
                _TOKEN_BUCKET_LUA, 1, rate_limit_key(), rate, burst, _time.time()
            )
            if result == 1:
                return True
        except _redis.RedisError:
            log.warning(
                "rate_limiter_redis_unavailable", system="discord", subsystem="utils"
            )
            return True
        if _time.monotonic() >= deadline:
            raise DiscordRateLimitTimeout(
                f"Discord rate limit: no token within {max_wait}s"
            )
        _time.sleep(0.05)
