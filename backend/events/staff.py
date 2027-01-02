from django.db import transaction

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from events.models import Event, EventRepeater
from org.discord_sync.gates import check_scoped_grant, grant_fence
from org.membership import resolve_or_create_org_user
from org.models import OrgLog
from org.standing import api as standing
from telemetry.logging import get_logger
from tournament.broadcast import tournament_changed_on_commit

log = get_logger(__name__)

_HELPERS = frozenset({"helpers"})


def set_staff(
    target: Event | EventRepeater,
    *,
    actor: CustomUser,
    host_id: int | None,
    helper_ids: list[int],
) -> None:
    """Apply the same membership and audit rules to series and event staff."""
    org = target.organization
    with grant_fence(org):
        target = type(target).objects.nocache().select_for_update().get(pk=target.pk)
        users = CustomUser.objects.nocache().in_bulk(
            [*helper_ids, *([host_id] if host_id is not None else [])]
        )
        previous_host_id = target.host_id
        previous_helper_ids = sorted(
            target.helpers.nocache().values_list("pk", flat=True)
        )
        new_staff = set(helper_ids) - set(previous_helper_ids)
        if host_id != previous_host_id and host_id is not None:
            new_staff.add(host_id)
        for user_id in sorted(new_staff):
            check_scoped_grant(org, users[user_id])
        for user in users.values():
            resolve_or_create_org_user(user, org)
        target.host_id = host_id
        target.save(update_fields=["host", "updated_at"])
        target.helpers.set(helper_ids)
        if isinstance(target, Event):
            # Re-adding someone directly restores operator and tournament
            # access, but not the inherited event management grant.
            removed = set(previous_helper_ids)
            if previous_host_id is not None:
                removed.add(previous_host_id)
            removed.difference_update(users)
            if removed:
                target.series_admins.remove(*removed)
            if removed or new_staff:
                tournament_changed_on_commit(target.tournament_id, "settings")
            result = standing.on_event_changed(
                target, fields=frozenset({"host", "helpers"})
            )
            details = {"event_id": target.pk}
            log_fields = result.log_fields()
        else:
            details = {"event_repeater_id": target.pk}
            log_fields = {}
        OrgLog.objects.create(
            organization=org,
            actor=actor,
            action="set_event_staff",
            details={
                **details,
                "host_id": host_id,
                "helper_ids": helper_ids,
                "previous_host_id": previous_host_id,
                "previous_helper_ids": previous_helper_ids,
            },
        )
        invalidate_after_commit(target)
    log.info(
        "event_staff_set",
        system="events",
        subsystem="services",
        org_id=org.pk,
        actor_id=actor.pk,
        host_id=host_id,
        helper_count=len(helper_ids),
        **details,
        **log_fields,
    )


@transaction.atomic
def dedupe_host_helpers(user: CustomUser) -> list[Event]:
    for series in (
        EventRepeater.objects.nocache()
        .select_for_update()
        .filter(host=user, helpers=user)
    ):
        series.helpers.remove(user)
        invalidate_after_commit(series)
    events = list(
        Event.objects.nocache()
        .select_for_update(of=("self",))
        .filter(
            pk__in=Event.objects.nocache().filter(host=user, helpers=user).values("pk")
        )
        .select_related("organization")
    )
    if not events:
        return []
    counts: dict[str, int] = {}
    for event in events:
        event.helpers.remove(user)
        result = standing.on_event_changed(event, fields=_HELPERS)
        for key, value in result.log_fields().items():
            counts[key] = counts.get(key, 0) + int(value)
    invalidate_after_commit(*events)
    log.info(
        "event_staff_deduped",
        system="events",
        subsystem="services",
        user_id=user.pk,
        event_ids=[event.pk for event in events],
        **counts,
    )
    return events
