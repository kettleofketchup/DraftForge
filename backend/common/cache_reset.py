"""Prefix-scoped cache resets for cacheops' Redis DB.

That DB also holds the Celery broker and the keys of every test run sharing the
Redis, so nothing here may FLUSHDB (cacheops' invalidate_all()).
"""

import re
from collections.abc import Callable

from cacheops.redis import redis_client
from django.conf import settings

_GLOB_SPECIAL = re.compile(r"([*?\[\]\\])")
_BATCH = 500
# Prefix of a test run's REDIS_KEY_NAMESPACE (backend/settings.py).
TEST_NAMESPACE = b"test-"
# django-redis keys are "<KEY_PREFIX>:<version>:<key>"; the stack has no KEY_PREFIX.
STACK_DJANGO_CACHE_PREFIX = ":"


def _glob_prefix(prefix: str) -> str:
    return _GLOB_SPECIAL.sub(r"\\\1", prefix) + "*"


def delete_prefixed(prefix: str, skip: Callable[[bytes], bool] | None = None) -> int:
    """Delete the keys starting with ``prefix``, except those ``skip`` keeps; return how many."""
    deleted = 0
    batch: list[bytes] = []
    for key in redis_client.scan_iter(match=_glob_prefix(prefix), count=_BATCH):
        raw = key if isinstance(key, bytes) else key.encode()
        if skip is not None and skip(raw):
            continue
        batch.append(raw)
        if len(batch) >= _BATCH:
            deleted += redis_client.delete(*batch)
            batch.clear()
    if batch:
        deleted += redis_client.delete(*batch)
    return deleted


def reset_stack_cache() -> int:
    """Delete this stack's cacheops and Django cache keys, leaving test runs' keys alone."""
    prefix: str = settings.CACHEOPS_PREFIX(None)
    own = len(prefix.encode())

    def test_run_key(key: bytes) -> bool:
        return key[own:].startswith(TEST_NAMESPACE)

    return delete_prefixed(prefix, test_run_key) + delete_prefixed(
        STACK_DJANGO_CACHE_PREFIX
    )
