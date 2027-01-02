from django.db.models import Prefetch, QuerySet

from app.models import CustomUser
from draft.models import DraftTeam, HeroDraft
from user.querysets import with_user_profiles


def herodraft_state_queryset() -> QuerySet[HeroDraft]:
    """HeroDraft loader whose HeroDraftSerializer cost is fixed per draft.

    Uncached: cacheops does not invalidate select_related joins, so a cached
    read would keep a stale game lineup or team captain.
    """
    users = with_user_profiles(CustomUser.objects.all(), dota=True)
    teams = DraftTeam.objects.select_related("tournament_team").nocache()
    return (
        HeroDraft.objects.nocache()
        .select_related(
            "game__tournament__league__organization",
            "game__tournament__organization",
            "game__active_lineup__radiant_state",
            "game__active_lineup__dire_state",
        )
        .prefetch_related(
            Prefetch("draft_teams", queryset=teams),
            Prefetch("draft_teams__tournament_team__captain", queryset=users),
            Prefetch("draft_teams__tournament_team__members", queryset=users),
            "rounds",
        )
    )
