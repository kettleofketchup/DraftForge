import os

from django.apps import AppConfig
from django.conf import settings

from common.cache_reset import reset_stack_cache


class AppConfig(AppConfig):
    name = "app"

    def ready(self) -> None:
        """Reset the stack's cache on test/dev boot; prod freshness is handled elsewhere.

        Production relies on two cheaper mechanisms than a reset on every boot:

        * `CACHEOPS_PREFIX` in settings — prefixes every cache key with
          the deploy version. New deploys orphan old keys automatically
          while restarts within the same deploy stay warm.
        * `post_save`/`post_delete` signals registered by cacheops for
          every model with `ops="all"` — writes invalidate the rows
          they touch.

        Test/dev environments DO want a hard reset on boot — rapid
        schema iteration, populate scripts that bypass signals, and
        test-suite state from previous runs can leave the cache out
        of sync with the DB. So when `NODE_ENV` is `test` or `dev`
        (or `TEST=true` env), `reset_stack_cache()` deletes the stack's
        own keys. Never `invalidate_all()`: that is FLUSHDB on a DB the
        Celery broker and concurrent test runs share, and a crash-looping
        stack process would wipe a running suite's keys on every boot.
        A `manage.py test` process skips the reset: its keys carry a fresh
        per-run prefix.

        Schema-change migrations that need to wipe a specific model's
        cache should call `invalidate_model(Model)` from inside the
        migration (`discordbot/migrations/0009_*` at tag 0.24.0 is an example).
        """
        if os.environ.get("DISABLE_CACHE", "false").lower() == "true":
            return

        node_env = os.environ.get("NODE_ENV", "").lower()
        is_test_env = (
            node_env in ("test", "dev") or os.environ.get("TEST", "").lower() == "true"
        )
        if not is_test_env or getattr(settings, "RUNNING_TESTS", False):
            return

        try:
            reset_stack_cache()
        except Exception:
            # Redis unreachable on boot — let the app continue, cacheops
            # has CACHEOPS_DEGRADE_ON_FAILURE=True for read-side resilience.
            pass
