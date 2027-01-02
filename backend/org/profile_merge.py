from django.db import transaction
from django.db.models import Model, Q

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from draft.services.hero_chat import repoint_chat_attribution
from draft.services.team_history import repoint_draft_identity
from events.eligibility import apply_admin_steam_account_id
from events.models import Event, EventRepeater
from events.signups.ledger import SignupActor
from events.signups.merge import merge_user_signups
from events.staff import dedupe_host_helpers
from league.mmr import merge_user_league_memberships
from league.models import LeagueLog, LeagueUser
from league.models_rating import LeagueMatchParticipant, LeagueRating
from org.accounts import (
    delete_counts,
    lock_account_memberships,
    merge_member_dependents,
    repoint_org_attribution,
)
from org.api_connections.identity import batch_identity_changes
from org.api_connections.lifecycle import handle_credential_owner_loss
from org.discord_sync.access import is_departed_org_member
from org.discord_sync.lifecycle import preserve_merged_membership
from org.integration import points as promotion_points
from org.integration.lifecycle import reconcile_promotion_identity
from org.mmr import merge_org_mmrs
from org.mmr_requests.services import repoint_mmr_requests
from org.models import OrgLog, OrgUser, PromoSend
from org.promotion.services import demote_colliding_earning_sends
from org.standing import api as standing
from seasons import hooks as season_hooks
from steam.models import LeaguePlayerStats, PlayerMatchStats
from surveys import hooks as survey_hooks
from telemetry.logging import get_logger
from tournament.models import Team
from tournament.services.team_state_recording import (
    team_ids_for_people,
    team_state_change,
)
from user.models import PositionsModel
from user.steam_accounts import log_steam_verification_change

log = get_logger(__name__)


@batch_identity_changes()
def merge_profiles(
    claimer: CustomUser, target_user: CustomUser, *, actor: SignupActor
) -> None:
    with transaction.atomic():
        repoint_draft_identity(target_user.pk, claimer.pk)
        with team_state_change(
            lambda: team_ids_for_people([claimer.pk, target_user.pk]),
            actor_id=actor.user.pk if actor.user else None,
            reason="Profile claim merge",
        ):
            _merge_profile_records(claimer, target_user, actor=actor)


def _merge_profile_records(
    claimer: CustomUser, target_user: CustomUser, *, actor: SignupActor
) -> None:
    """
    Merge target_user's profile into claimer.

    Transfers:
    - Steam ID and profile data
    - All foreign key references
    - Then deletes target_user
    """
    lock_account_memberships([target_user, claimer])
    handle_credential_owner_loss(target_user)
    stub_steam_id = target_user.steam_account_id
    # Both Discord IDs, before anything is merged, for the promotion
    # points settled once the sends have moved.
    merged_discord_ids = {claimer.discordId or "", target_user.discordId or ""}

    if target_user.nickname and not claimer.nickname:
        claimer.nickname = target_user.nickname
    if target_user.avatar and not claimer.avatar:
        claimer.avatar = target_user.avatar

    if target_user.positions and not claimer.positions:
        positions_data = {
            "carry": target_user.positions.carry,
            "mid": target_user.positions.mid,
            "offlane": target_user.positions.offlane,
            "soft_support": target_user.positions.soft_support,
            "hard_support": target_user.positions.hard_support,
        }
        claimer.positions = PositionsModel.objects.create(**positions_data)

    # ============================================================
    # Transfer all foreign key references from target to claimer
    # ============================================================

    # OrgUser memberships
    pairs: list[tuple[OrgUser, OrgUser]] = []
    for org_user in OrgUser.objects.filter(user=target_user):
        existing = OrgUser.objects.filter(
            user=claimer, organization=org_user.organization
        ).first()
        if existing:
            preserve_merged_membership(org_user, existing)
            merge_org_mmrs(org_user, existing)
            pairs.append((org_user, existing))
        else:
            org_user.user = claimer
            org_user.save()
    survey_hooks.identity_merged(target_user.pk, claimer.pk)
    season_hooks.identity_merged(target_user.pk, claimer.pk)
    standing.merge_users(target_user, claimer, member_pairs=pairs)
    repoint_org_attribution(target_user, claimer)
    repoint_chat_attribution(target_user, claimer)
    league_pairs = merge_user_league_memberships(target_user, claimer, pairs)
    repoint_mmr_requests(claimer, target_user, pairs, league_pairs)

    def discard(obj: Model) -> None:
        pk = obj.pk
        deleted = delete_counts(obj)
        log.info(
            "profile_claim_row_discarded",
            system="org",
            subsystem="claim",
            model=obj._meta.label,
            pk=pk,
            deleted=deleted,
            claimer_id=claimer.pk,
            target_user_id=target_user.pk,
        )

    for org_user, keep_ou in pairs:
        merge_member_dependents(org_user, keep_ou, discard=discard)
        org_user.delete()
    LeagueUser.objects.filter(pk__in=[lu.pk for lu, _ in league_pairs]).delete()

    staffed = Event.objects.nocache().filter(
        Q(host=target_user) | Q(helpers=target_user)
    )
    staffed_ids = set(staffed.values_list("pk", flat=True))
    stale_events = list(Event.objects.nocache().filter(pk__in=staffed_ids))
    Event.objects.filter(host=target_user).update(host=claimer)
    for event in list(Event.objects.nocache().filter(helpers=target_user)):
        event.helpers.add(claimer)
        event.helpers.remove(target_user)
    for event in Event.objects.nocache().filter(series_admins=target_user):
        event.series_admins.add(claimer)
        event.series_admins.remove(target_user)
    EventRepeater.objects.filter(host=target_user).update(host=claimer)
    for series in EventRepeater.objects.nocache().filter(helpers=target_user):
        series.helpers.add(claimer)
        series.helpers.remove(target_user)
        invalidate_after_commit(series)
    dedupe_host_helpers(claimer)
    if staffed_ids:
        invalidate_after_commit(
            *stale_events,
            *Event.objects.nocache().filter(pk__in=staffed_ids),
        )

    merge_user_signups(target_user, claimer, actor=actor)

    # Teams before tournaments: removing target_user from tournament.users
    # cascades to team.members and would run succession first.
    for team in (
        Team.objects.nocache()
        .filter(
            Q(members=target_user)
            | Q(captain=target_user)
            | Q(deputy_captain=target_user)
        )
        .distinct()
    ):
        team.replace_member(target_user, claimer)

    # Tournament participations (M2M)
    for tournament in target_user.tournaments.all():
        if claimer not in tournament.users.all():
            tournament.users.add(claimer)
        tournament.users.remove(target_user)

    # HeroDraftEvent is tied to draft_team, not a user; nothing to move

    # League ratings
    for rating in LeagueRating.objects.filter(player=target_user):
        existing = LeagueRating.objects.filter(
            player=claimer, league=rating.league
        ).first()
        if existing:
            rating.delete()
        else:
            rating.player = claimer
            rating.save()

    # League match participations
    LeagueMatchParticipant.objects.filter(player=target_user).update(player=claimer)

    # Steam match stats
    PlayerMatchStats.objects.filter(user=target_user).invalidated_update(user=claimer)

    # League player stats
    for stats in LeaguePlayerStats.objects.filter(user=target_user):
        existing = LeaguePlayerStats.objects.filter(
            user=claimer, league_id=stats.league_id
        ).first()
        if existing:
            existing.games_played += stats.games_played
            existing.wins += stats.wins
            existing.losses += stats.losses
            existing.total_kills += stats.total_kills
            existing.total_deaths += stats.total_deaths
            existing.total_assists += stats.total_assists
            existing.total_gpm += stats.total_gpm
            existing.total_xpm += stats.total_xpm
            existing.recalculate_averages()
            existing.save()
            stats.delete()
        else:
            stats.user = claimer
            stats.save()

    # Audit logs
    OrgLog.objects.filter(actor=target_user).update(actor=claimer)
    OrgLog.objects.filter(target_user=target_user).update(target_user=claimer)
    LeagueLog.objects.filter(actor=target_user).update(actor=claimer)
    LeagueLog.objects.filter(target_user=target_user).update(target_user=claimer)

    demote_colliding_earning_sends(claimer, target_user)
    reconcile_promotion_identity(claimer, target_user)
    PromoSend.objects.filter(sender=target_user).update(sender=claimer)
    PromoSend.objects.filter(recipient=target_user).update(recipient=claimer)
    promotion_points.settle_after_merge(claimer, merged_discord_ids)

    for org in list(target_user.promoter_organizations.all()):
        if not is_departed_org_member(claimer, org.pk):
            org.promoters.add(claimer)
        org.promoters.remove(target_user)
        invalidate_after_commit(org)

    # Free the unique steam_account_id before claimer.save() takes it
    target_user.steam_account_id = None
    target_user.steamid = None
    target_user.save(update_fields=["steam_account_id", "steamid"])

    verify_grant = (
        apply_admin_steam_account_id(claimer, stub_steam_id, actor=actor.user)
        if stub_steam_id is not None
        else None
    )

    claimer.save()
    if verify_grant is not None:
        log_steam_verification_change(claimer, actor.user, verify_grant.org_id, True)
    target_user.delete()
