from draft.models import HeroDraft, HeroDraftState
from draft.services.hero_chat import reconcile_draft_memberships


def reset_herodraft(draft: HeroDraft) -> None:
    """Return a hero draft to waiting_for_captains, dropping its rounds and events."""
    draft.rounds.all().delete()
    draft.events.all().delete()
    reserve = draft.snapshot_timer_options(draft.game.tournament)
    for team in draft.draft_teams.all():
        team.is_ready = False
        team.is_connected = False
        team.is_first_pick = None
        team.is_radiant = None
        team.reserve_time_remaining = reserve
        team.save()
    draft.state = HeroDraftState.WAITING_FOR_CAPTAINS
    draft.roll_winner = None
    draft.paused_at = None
    draft.is_manual_pause = False
    draft.save()
    reconcile_draft_memberships(draft.pk)
