from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from org.conduct.constants import Outcome
from org.conduct.gate import conduct_gate
from org.models_conduct import AttendanceOutcome
from surveys.schemas import Audience


def prerequisites_ready(event: Event, *, audience: Audience) -> bool:
    return event.state == EventState.COMPLETED and (
        audience == "staff"
        or (
            conduct_gate(event.organization_id).feature_on
            and event.conduct_finalized_at is not None
        )
    )


def eligible_user_ids(event: Event, *, audience: Audience) -> frozenset[int]:
    if audience not in {"attendees", "staff", "both"}:
        raise ValueError("invalid_audience")
    if not prerequisites_ready(event, audience=audience):
        return frozenset()
    users: set[int] = set()
    if audience in {"attendees", "both"}:
        users.update(
            AttendanceOutcome.objects.nocache()
            .filter(
                event_id=event.pk,
                organization_id=event.organization_id,
                org_user__organization_id=event.organization_id,
                outcome=Outcome.ATTENDED,
                finalized_at__isnull=False,
                voided_at__isnull=True,
            )
            .values_list("org_user__user_id", flat=True)
        )
    if audience in {"staff", "both"}:
        users.update(event.helpers.nocache().values_list("pk", flat=True))
        if event.host_id is not None:
            users.add(event.host_id)
    return frozenset(
        CustomUser.objects.nocache()
        .filter(pk__in=users, is_active=True)
        .values_list("pk", flat=True)
    )
