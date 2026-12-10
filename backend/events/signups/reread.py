"""Fresh, cache-bypassing reads taken before a locked signup step."""

from events.models import Event, EventSignup


def _reread_event(event: Event) -> Event:
    # The caller's instance can come from cacheops and be stale.
    return Event.objects.nocache().get(pk=event.pk)


def _reread_signup(signup: EventSignup) -> None:
    signup.refresh_from_db(
        from_queryset=EventSignup.objects.nocache().select_related(
            "event", "user__base_profile"
        )
    )
