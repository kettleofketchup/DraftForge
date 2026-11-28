from asgiref.sync import async_to_sync
from cacheops.invalidation import invalidate_dict
from channels import layers
from django.db import transaction
from django.db.models.signals import pre_delete, pre_save
from django.dispatch import receiver

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from draft.models import (
    Draft,
    DraftRound,
    DraftTeam,
    HeroDraft,
    HeroDraftRound,
    HeroDraftState,
)
from draft.services.hero_chat import (
    chat_roster_field,
    reconcile_draft_memberships,
    repoint_draft_memberships,
    schedule_roster_tenure,
)
from draft.services.hero_reset import reset_herodraft
from telemetry.logging import get_logger
from tournament.models import Game, GameLineupRevision, Team
from tournament.services.game_lineup import LineupError, lineup_correcting

log = get_logger(__name__)


def herodraft_chat_roster_tenure(
    sender: type,
    instance: Team | CustomUser,
    action: str,
    pk_set: set[int] | None,
    reverse: bool = False,
    using: str = "default",
    **kwargs: object,
) -> None:
    """Write chat tenure for every roster edit, forward and reverse."""
    if action == "pre_clear":
        if reverse:
            before = (
                Team.members.through.objects.using(using)
                .nocache()
                .filter(customuser=instance)
                .values_list("team_id", flat=True)
            )
        else:
            before = (
                Team.members.through.objects.using(using)
                .nocache()
                .filter(team=instance)
                .values_list("customuser_id", flat=True)
            )
        instance._chat_tenure_before_clear = set(before)  # type: ignore[union-attr]
        return
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    if action == "post_clear":
        changed: set[int] = set(getattr(instance, "_chat_tenure_before_clear", set()))
        instance._chat_tenure_before_clear = set()  # type: ignore[union-attr]
    else:
        changed = set(pk_set or ())
    if reverse:
        schedule_roster_tenure(changed, [instance.pk])
    else:
        schedule_roster_tenure([instance.pk], changed)


@receiver(
    pre_delete,
    sender="tournament.Team",
    dispatch_uid="draft_invalidate_rounds_for_deleted_team",
)
def invalidate_rounds_for_deleted_team(
    sender: type[Team], instance: Team, **kwargs: object
) -> None:
    """SET_NULL on drafting_team is a plain UPDATE that cacheops never sees."""
    draft_ids = sorted(
        set(
            DraftRound.objects.nocache()
            .filter(drafting_team=instance)
            .values_list("draft_id", flat=True)
        )
    )
    if not draft_ids:
        return
    log.debug(
        "draft_rounds_team_deleted",
        system="tournament",
        subsystem="draft",
        team_id=instance.pk,
        draft_ids=draft_ids,
    )
    drafts = list(Draft.objects.nocache().filter(pk__in=draft_ids))

    def _invalidate_rounds() -> None:
        for draft_id in draft_ids:
            invalidate_dict(DraftRound, {"draft_id": draft_id})

    transaction.on_commit(_invalidate_rounds)
    invalidate_after_commit(*drafts)


@receiver(
    pre_save,
    sender="tournament.Game",
    dispatch_uid="draft_reset_herodraft_on_team_change",
)
def reset_herodraft_on_team_change(
    sender: type[Game], instance: Game, **kwargs: object
) -> None:
    """Issue #235: bracket reset leaves stale HeroDraft with old captains.

    A HeroDraft holds its captains via DraftTeam.tournament_team, captured
    at draft-creation time. When the underlying Game's radiant_team or
    dire_team is rewritten — by ``save_bracket`` (full bracket re-save) or
    ``advance_winner`` (re-advancing a different winner into a downstream
    match) — the Game's teams change but the DraftTeam rows still point at
    the *previous* teams. The draft UI then renders the wrong captains and
    no client reload recovers it.

    Catch every team-mutation path in one place: just before Game.save()
    commits, compare the new (radiant_team_id, dire_team_id) against what
    is still in the DB. If either changed and the game has a HeroDraft,
    reset the draft **in place**:

      - Repoint each DraftTeam.tournament_team at the Game's new team so
        captains resolve correctly.
      - Wipe HeroDraftRound rows (the picks/bans were made by the *wrong*
        captain — carrying them over is worse than starting fresh).
      - Reset DraftTeam state (is_ready / is_connected / reserve_time) and
        HeroDraft scheduling fields (roll_winner / paused_at / resuming_until /
        is_manual_pause) back to defaults, transition to
        WAITING_FOR_CAPTAINS.
      - Keep HeroDraftEvent rows — they're the audit trail of the wrong
        setup; clearing them would hide that it ever happened.

    The HeroDraft PK is preserved, so any external reference (the Discord-
    posted /herodraft/{pk}/ link from notify_herodraft_created, etc.)
    keeps working after the reset.

    Edge case — Game slot cleared to NULL: DraftTeam.tournament_team is
    non-nullable, so the in-place reset can't repoint to None. Fall back
    to deleting the HeroDraft. When the bracket is re-saved with real
    teams create_herodraft rebuilds; the Discord link 404s in this narrow
    window.
    """
    if not instance.pk:
        return

    try:
        prior = sender.objects.only("radiant_team_id", "dire_team_id").get(
            pk=instance.pk
        )
    except sender.DoesNotExist:
        return

    if (
        prior.radiant_team_id == instance.radiant_team_id
        and prior.dire_team_id == instance.dire_team_id
    ):
        return

    draft = HeroDraft.objects.filter(game_id=instance.pk).first()
    if not draft:
        return

    teams_cleared = instance.radiant_team_id is None or instance.dire_team_id is None

    if teams_cleared:
        log.info(
            "herodraft_deleted_on_team_cleared",
            system="app",
            subsystem="signals",
            game_id=instance.pk,
            herodraft_id=draft.pk,
            prior_radiant_team_id=prior.radiant_team_id,
            new_radiant_team_id=instance.radiant_team_id,
            prior_dire_team_id=prior.dire_team_id,
            new_dire_team_id=instance.dire_team_id,
        )
    else:
        log.info(
            "herodraft_reset_on_team_change",
            system="app",
            subsystem="signals",
            game_id=instance.pk,
            herodraft_id=draft.pk,
            prior_radiant_team_id=prior.radiant_team_id,
            new_radiant_team_id=instance.radiant_team_id,
            prior_dire_team_id=prior.dire_team_id,
            new_dire_team_id=instance.dire_team_id,
        )

    if teams_cleared:
        draft_pk = draft.pk
        draft.delete()
        transaction.on_commit(
            lambda: _broadcast_draft_event(draft_pk, "draft_invalidated", instance.pk),
            robust=True,
        )
        return

    # Repoint DraftTeams at the Game's new teams. The Game row hasn't been
    # written yet (we're in pre_save), so the new IDs live on `instance`,
    # not in the DB. Match prior assignments to new slots by the prior
    # tournament_team_id.
    reserve_ms = draft.snapshot_timer_options(instance.tournament)
    updated_draft_teams = []
    for dt in DraftTeam.objects.filter(draft=draft):
        if dt.tournament_team_id == prior.radiant_team_id:
            new_team_id = instance.radiant_team_id
        elif dt.tournament_team_id == prior.dire_team_id:
            new_team_id = instance.dire_team_id
        else:
            # Shouldn't happen — DraftTeam.tournament_team should always
            # match one of the Game's two teams. Skip rather than crash.
            continue
        dt.tournament_team_id = new_team_id
        dt.is_ready = False
        dt.is_connected = False
        # Clear roll-aftermath choices — leaving these set would make
        # do_submit_choice reject the new captains with "already chosen"
        # even though the draft is back at WAITING_FOR_CAPTAINS. Matches
        # what reset_draft does in draft/views/hero.py.
        dt.is_first_pick = None
        dt.is_radiant = None
        dt.reserve_time_remaining = reserve_ms
        dt.save()
        updated_draft_teams.append(dt)

    repoint_draft_memberships(
        draft.pk,
        [prior.radiant_team_id, prior.dire_team_id],
        [instance.radiant_team_id, instance.dire_team_id],
    )
    reconcile_draft_memberships(draft.pk)

    # Wipe picks/bans — they belong to the wrong captain. `draft.herodraftround`
    # is NOT in CACHEOPS so the bulk delete doesn't need cache invalidation
    # of its own; the parent HeroDraft invalidation below covers any
    # consumer that re-prefetches rounds.
    HeroDraftRound.objects.filter(draft=draft).delete()

    # Reset HeroDraft scheduling fields and state. Keep HeroDraftEvent rows
    # as the audit trail.
    draft.state = HeroDraftState.WAITING_FOR_CAPTAINS
    draft.roll_winner = None
    draft.paused_at = None
    draft.resuming_until = None
    draft.is_manual_pause = False
    draft.save()

    # Model.save() → invalidate_obj fires while save_bracket's
    # @transaction.atomic is still open, so a concurrent reader could re-cache
    # the pre-update rows (old captains) before COMMIT, defeating the reset.
    # `invalidate_after_commit` invalidates again on transaction.on_commit.
    invalidate_after_commit(draft, *updated_draft_teams)

    # Defer the broadcast to commit too. If we fired now, clients would
    # receive draft_reset, immediately refetch from the API, and read the
    # pre-commit rows (or repopulate cacheops with them) — defeating the
    # whole reset for any reader that's faster than the COMMIT.
    draft_pk = draft.pk
    transaction.on_commit(
        lambda: _broadcast_draft_event(draft_pk, "draft_reset", instance.pk),
        robust=True,
    )


def _broadcast_draft_event(draft_pk: int, event_type: str, game_id: int) -> None:
    """Send a HeroDraftConsumer event to the draft's channel group.

    Best-effort: a missing channel layer (tests, fallback to in-memory)
    or send failure must NOT raise — the data-integrity guarantees are
    the row updates that already committed, not the broadcast.
    """
    try:
        channel_layer = layers.get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(
            f"herodraft_{draft_pk}",
            {
                "type": "herodraft.event",
                "event_type": event_type,
                "event_id": None,
                "draft_team": None,
                "metadata": {
                    "reason": "teams_changed",
                    "game_id": game_id,
                },
                "timestamp": None,
                **chat_roster_field(draft_pk, event_type),
            },
        )
    except Exception as exc:
        log.warning(
            "herodraft_broadcast_failed",
            system="app",
            subsystem="signals",
            event_type=event_type,
            herodraft_id=draft_pk,
            error=str(exc),
        )


HERODRAFT_UNDERWAY: frozenset[str] = frozenset(
    {HeroDraftState.DRAFTING, HeroDraftState.PAUSED, HeroDraftState.RESUMING}
)
HERODRAFT_FINISHED: frozenset[str] = frozenset(
    {HeroDraftState.COMPLETED, HeroDraftState.ABANDONED}
)


def _pinned_captains(revision: GameLineupRevision) -> dict[int, int | None]:
    return {
        revision.radiant_team_identity_id: revision.radiant_state.payload["captain_id"],
        revision.dire_team_identity_id: revision.dire_state.payload["captain_id"],
    }


@receiver(lineup_correcting, dispatch_uid="draft_herodraft_lineup_correcting")
def herodraft_on_lineup_correcting(
    sender: type,
    game: Game,
    previous: GameLineupRevision | None,
    revision: GameLineupRevision,
    using: str = "default",
    **kwargs: object,
) -> None:
    """Reset a pregame hero draft the corrected lineup no longer matches.

    Team changes are reset by ``reset_herodraft_on_team_change`` when the game
    saves; a same-teams correction that changes a side's captain resets here.
    A draft already under way is never reset by a correction.
    """
    draft = (
        HeroDraft.objects.using(using)
        .select_for_update()
        .select_related("game__tournament")
        .filter(game_id=game.pk)
        .first()
    )
    if draft is None or draft.state in HERODRAFT_FINISHED:
        return
    pair_changed = (game.radiant_team_id, game.dire_team_id) != (
        revision.radiant_team_identity_id,
        revision.dire_team_identity_id,
    )
    if previous is not None:
        before = _pinned_captains(previous)
    else:
        before = dict(
            Team.objects.using(using)
            .nocache()
            .filter(pk__in=[game.radiant_team_id, game.dire_team_id])
            .values_list("pk", "captain_id")
        )
    if not pair_changed and before == _pinned_captains(revision):
        return
    if draft.state in HERODRAFT_UNDERWAY:
        raise LineupError(
            "lineup_herodraft_in_progress",
            "This game's hero draft is under way; finish or reset it before "
            "recording a different lineup.",
            status_code=409,
            details={"herodraft_state": draft.state},
        )
    if pair_changed:
        return
    reset_herodraft(draft)
    log.info(
        "herodraft_reset_on_lineup_correction",
        system="herodraft",
        subsystem="signals",
        game_id=game.pk,
        herodraft_id=draft.pk,
        revision_id=str(revision.pk),
    )
    invalidate_after_commit(draft)
    draft_pk, game_pk = draft.pk, game.pk
    transaction.on_commit(
        lambda: _broadcast_draft_event(draft_pk, "draft_reset", game_pk),
        robust=True,
    )
