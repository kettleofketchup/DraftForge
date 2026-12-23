"""Cache reset for test processes, scoped to this run's Redis namespace.

cacheops' invalidate_all() is FLUSHDB on DB 1, which the running test stack
also uses for its cache and Celery broker; this deletes only this run's keys.
"""

from django.conf import settings

from common.cache_reset import delete_prefixed


def flush_run_cache() -> int:
    """Delete this run's cacheops and Django cache keys; return how many."""
    namespace: str = getattr(settings, "REDIS_KEY_NAMESPACE", "")
    if not namespace:
        raise RuntimeError("flush_run_cache() needs a test-run REDIS_KEY_NAMESPACE")
    return delete_prefixed(settings.CACHEOPS_PREFIX(None)) + delete_prefixed(namespace)
