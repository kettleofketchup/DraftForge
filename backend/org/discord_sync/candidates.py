from collections.abc import Iterator

from django.db.models import Q

from app.models import CustomUser
from events.models import Event
from league.models import League
from org.models import Organization, OrgDiscordMembershipRun, OrgUser


def for_run(run: OrgDiscordMembershipRun) -> Iterator[CustomUser]:
    staged = {
        member["discord_id"]
        for page in run.pages.order_by("page_index").iterator(chunk_size=100)
        for member in page.members
        if not member["bot"]
    }
    org = Organization.objects.nocache().get(pk=run.organization_id)
    member_ids = (
        OrgUser.objects.nocache()
        .active()
        .filter(organization_id=org.pk)
        .values("user_id")
    )
    leagues = League.objects.nocache().filter(organization_id=org.pk)
    events = Event.objects.nocache().filter(organization_id=org.pk)
    users = (
        CustomUser.objects.nocache()
        .filter(
            Q(pk__in=member_ids)
            | Q(pk__in=org.staff.values("pk"))
            | Q(pk__in=org.promoters.values("pk"))
            | Q(pk__in=leagues.values("admins"))
            | Q(pk__in=leagues.values("staff"))
            | Q(pk__in=events.values("host_id"))
            | Q(pk__in=events.values("helpers"))
        )
        .exclude(discordId__isnull=True)
        .exclude(discordId="")
        .exclude(discordId__in=run.checks.values("discord_id"))
        .order_by("pk")
    )
    seen: set[str] = set(staged)
    for user in users.iterator(chunk_size=100):
        if user.discordId not in seen:
            seen.add(user.discordId)
            yield user
