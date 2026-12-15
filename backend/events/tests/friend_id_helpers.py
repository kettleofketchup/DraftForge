"""Steam Friend ID lookup stand-ins shared by signup tests."""

from collections.abc import Callable

from django.core.cache import cache

from steam.services.account_lookup import cached_exists_key, unreachable_key

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
NOTICE = (
    "Steam couldn't be reached to confirm your Friend ID {id}. "
    "You're signed up; organizers will see it as unconfirmed."
)


def fake_ensure(answer: bool | None) -> Callable[..., bool | None]:
    """An ensure_steam_account_exists stand-in that leaves the cache as Steam would."""

    def ensure(account_id: int, **_kwargs: object) -> bool | None:
        if answer is None:
            cache.set(unreachable_key(account_id), True, 120)
        else:
            cache.set(cached_exists_key(account_id), answer, 900)
        return answer

    return ensure
