"""Keeping an event's tournament in step: creation, config cascade, roster sync and restart."""

from collections.abc import Collection, Mapping
from typing import Any

from django.db import transaction

from app.cache_utils import invalidate_after_commit, invalidate_obj
from app.models import CustomUser
from draft.catalogs.validation import canonical_digest
from draft.services.configuration.registry import RegistrySubject, registry_for_subject
from draft.services.configuration.resolution import (
    OWNER_CONFIGURATION_FIELDS,
    tournament_configuration_values,
    validate_owner_configuration,
)
from draft.services.team import apply_draft_options
from events.constants import (
    EVENT_REOPEN_TRANSITIONS,
    EVENT_RESTART_TRANSITIONS,
    EventState,
)
from events.lobby_password import push_lobby_password_to_tournament
from events.models import Event, EventRepeater, EventSignup
from events.ready_check_core import cancel_ready_check
from events.reopen import ReopenNotPermitted, reopen_event
from events.roster import (
    RosterPhase,
    RosterSyncResult,
    leaving_statuses,
    roster_phase,
    roster_statuses,
    start_phase,
    team_bound_user_pks,
)
from events.signups.recording import _staff_or_system_actor
from telemetry.logging import get_logger
from tournament.models import Tournament

logger = get_logger(__name__)


def _log_kept_on_team(
    event: Event, tournament: Tournament, user_id: int, **context: str
) -> None:
    logger.info(
        "event_roster_sync_skipped_team_member",
        system="events",
        subsystem="services",
        event_id=event.pk,
        tournament_id=tournament.pk,
        user_id=user_id,
        **context,
    )


LOBBY_CONFIG_FIELDS = [
    "game_mode",
    "custom_game_name",
    "captains_draft_time",
    "lobby_steam_league_id",
    # dota_lobby settings (DotaLobbyConfigMixin) and the event's password.
    "dota_lobby_mode",
    "dota_lobby_launch",
    "dota_lobby_region",
    "discord_send_lobby_info",
    "dota_lobby_password",
]

DISCORD_TOURNAMENT_CONFIG_FIELDS = [
    "auto_create_hero_drafts",
    "discord_send_draft_link",
    "discord_send_herodraft_link",
]

EVENT_DRAFT_OPTIONS_FIELDS: dict[str, str] = {
    "draft_timer_enabled": "timer_enabled",
    "draft_grace_time_ms": "grace_time_ms",
    "draft_reserve_time_ms": "reserve_time_ms",
    "draft_timeout_action": "timeout_action",
    "hero_timer_enabled": "hero_timer_enabled",
    "hero_grace_time_ms": "hero_grace_time_ms",
    "hero_reserve_time_ms": "hero_reserve_time_ms",
    "hero_draft_config": "hero_draft_config",
}

_TOURNAMENT_OWNER_FIELDS = ("auto_create_hero_drafts", "game_type", "people_per_team")


def owner_configuration_values(owner: object) -> dict[str, object]:
    return {field: getattr(owner, field) for field in OWNER_CONFIGURATION_FIELDS}


def same_selection(left: object, right: object) -> bool:
    return canonical_digest(left) == canonical_digest(right)


def validate_tournament_sync(
    event_values: Mapping[str, object],
    tournament: Tournament | None,
    *,
    config_changed: bool,
) -> None:
    """Raise ConfigurationError if syncing these event values would misconfigure the tournament."""
    if tournament is None or tournament.state != "future":
        return
    before = tournament_configuration_values(tournament)
    effective = {
        **before,
        **{field: event_values[field] for field in _TOURNAMENT_OWNER_FIELDS},
    }
    if config_changed:
        effective["hero_draft_config"] = event_values["hero_draft_config"]
    validate_owner_configuration(
        before=before,
        effective=effective,
        registry=registry_for_subject(
            RegistrySubject(kind="tournament", pk=tournament.pk)
        ),
    )


def event_draft_option_values(event: Event | EventRepeater) -> dict[str, Any]:
    return {field: getattr(event, field) for field in EVENT_DRAFT_OPTIONS_FIELDS}


def changed_draft_option_fields(
    before: dict[str, Any], event: Event | EventRepeater
) -> frozenset[str]:
    after = event_draft_option_values(event)
    return frozenset(f for f, v in after.items() if before.get(f) != v)


def apply_event_draft_options(
    event: Event, tournament: Tournament, fields: Collection[str] | None = None
) -> None:
    names = EVENT_DRAFT_OPTIONS_FIELDS if fields is None else fields
    data = {EVENT_DRAFT_OPTIONS_FIELDS[f]: getattr(event, f) for f in names}
    if data:
        apply_draft_options(tournament, data)


@transaction.atomic
def create_tournament_for_event(event: Event) -> Tournament:
    """Create a future Tournament from event template fields. Returns Tournament."""
    tournament = Tournament.objects.create(
        name=event.tournament_name,
        league=event.tournament_league,
        tournament_type=event.tournament_type,
        game_type=event.game_type,
        draft_type=event.draft_type,
        people_per_team=event.people_per_team,
        number_of_teams=event.number_of_teams,
        date_played=event.tournament_date or event.scheduled_at,
        timezone=event.timezone,
        game_mode=event.game_mode,
        custom_game_name=event.custom_game_name,
        captains_draft_time=event.captains_draft_time,
        lobby_steam_league_id=event.lobby_steam_league_id,
        auto_create_hero_drafts=event.auto_create_hero_drafts,
        discord_send_draft_link=event.discord_send_draft_link,
        discord_send_herodraft_link=event.discord_send_herodraft_link,
        dota_lobby_mode=event.dota_lobby_mode,
        dota_lobby_launch=event.dota_lobby_launch,
        dota_lobby_region=event.dota_lobby_region,
        discord_send_lobby_info=event.discord_send_lobby_info,
        dota_lobby_password=event.dota_lobby_password,
        state="future",
    )
    apply_event_draft_options(event, tournament)
    event.tournament = tournament
    event.save(update_fields=["tournament", "updated_at"])
    invalidate_after_commit(event)
    return tournament


def finalize_event_tournament(event: Event) -> None:
    """Transition linked tournament from future to in_progress."""
    if event.tournament and event.tournament.state == "future":
        event.tournament.state = "in_progress"
        event.tournament.save(update_fields=["state"])
        invalidate_obj(event.tournament)


def sync_tournament_from_event(
    event: Event, changed_draft_fields: Collection[str] = ()
) -> dict[str, Any]:
    """Cascade event config changes to linked Tournament.

    Only the draft option fields in ``changed_draft_fields`` reach the
    tournament's DraftOptions, so options edited on the tournament survive
    unrelated event saves.

    Returns dict with 'synced' (bool) and 'warning' (str or None).
    """
    if not event.tournament:
        return {"synced": False, "warning": None}

    state = event.tournament.state
    if state == "future":
        with transaction.atomic():
            validate_tournament_sync(
                owner_configuration_values(event),
                event.tournament,
                config_changed="hero_draft_config" in changed_draft_fields,
            )
            event.tournament.name = event.tournament_name
            event.tournament.league = event.tournament_league
            event.tournament.tournament_type = event.tournament_type
            event.tournament.game_type = event.game_type
            event.tournament.draft_type = event.draft_type
            event.tournament.people_per_team = event.people_per_team
            event.tournament.number_of_teams = event.number_of_teams
            event.tournament.date_played = event.tournament_date or event.scheduled_at
            event.tournament.timezone = event.timezone
            for field in LOBBY_CONFIG_FIELDS + DISCORD_TOURNAMENT_CONFIG_FIELDS:
                setattr(event.tournament, field, getattr(event, field))
            event.tournament.save()
            apply_event_draft_options(event, event.tournament, changed_draft_fields)
            invalidate_obj(event.tournament)
            return {"synced": True, "warning": None}
    elif state == "in_progress":
        warning = "Tournament is in progress. Changes were saved to the event but not applied to the active tournament."
        if push_lobby_password_to_tournament(event):
            warning += " The new lobby password applies to lobbies created from now on."
        return {"synced": False, "warning": warning}
    else:
        return {
            "synced": False,
            "warning": "Tournament has already completed. Changes were saved to the event only.",
        }


@transaction.atomic
def restart_event_tournament(
    event: Event, *, actor: CustomUser | None = None, can_reopen: bool = False
) -> Tournament:
    """Delete existing tournament, create fresh one, reopen signups.

    Re-adds the SIGNUPS_OPEN roster: CONFIRMED, plus APPROVED when roll call
    is disabled (same rule as approve_signup). A completed or cancelled event
    needs ``can_reopen`` and goes through reopen_event, which takes back the
    host and helper points.
    """
    event = Event.objects.nocache().select_for_update().get(pk=event.pk)
    if not event.tournament:
        raise ValueError("No tournament to restart.")
    cancel_ready_check(event, actor=_staff_or_system_actor(actor), reason="restarted")

    if event.state in EVENT_REOPEN_TRANSITIONS:
        if not can_reopen:
            raise ReopenNotPermitted(
                "Only an organization admin can restart a closed event."
            )
        if not reopen_event(event, actor=actor).reopened:
            raise ValueError("The event changed while restarting; try again.")
    elif event.state != EventState.SIGNUPS_OPEN:
        event.transition_state(
            EventState.SIGNUPS_OPEN, transitions=EVENT_RESTART_TRANSITIONS
        )

    old_tournament = event.tournament
    event.tournament = None
    event.save(update_fields=["tournament", "updated_at"])
    old_tournament.delete()

    create_tournament_for_event(event)
    return sync_event_roster(event, RosterPhase.SIGNUPS).tournament


@transaction.atomic
def sync_event_roster(
    event: Event, phase: RosterPhase | None = None
) -> RosterSyncResult:
    """Bring event.tournament.users in line with the roster rule for a phase.

    Creates the tournament if missing (#200). Adds every signup whose status
    joins the roster; removes signed-up users whose status left it, except
    members, captains and deputies of a team in the tournament, who are kept
    and reported. DROPPED players always leave. Users on the roster without a
    signup are left alone.
    Idempotent. M2M writes are not tracked by cacheops, so the tournament,
    the event and every touched user are invalidated on commit.
    """
    phase = phase or roster_phase(event)
    if event.tournament is None:
        create_tournament_for_event(event)
        event.refresh_from_db()
    tournament = event.tournament

    added = [
        signup.user
        for signup in EventSignup.objects.nocache()
        .filter(event=event, status__in=roster_statuses(event, phase))
        .select_related("user")
    ]
    tournament.users.add(*added)

    leaving = list(
        tournament.users.all()
        .nocache()
        .filter(
            event_signups__event=event,
            event_signups__status__in=leaving_statuses(event, phase),
        )
        .distinct()
    )
    team_bound = team_bound_user_pks(tournament) if leaving else set()
    kept_on_team = [user for user in leaving if user.pk in team_bound]
    removed = [user for user in leaving if user.pk not in team_bound]
    tournament.users.remove(*removed)
    for user in kept_on_team:
        _log_kept_on_team(event, tournament, user.pk, phase=str(phase))

    sync_fields: dict[str, object] = {
        "system": "events",
        "subsystem": "services",
        "event_id": event.pk,
        "tournament_id": tournament.pk,
        "phase": str(phase),
        "added_count": len(added),
        "removed_count": len(removed),
        "kept_on_team_count": len(kept_on_team),
    }
    if phase == RosterPhase.ROLL_CALL:
        logger.info("event_roster_synced_on_roll_call", **sync_fields)
    else:
        logger.info("event_tournament_roster_synced", **sync_fields)
    invalidate_after_commit(tournament, event, *added, *removed)
    return RosterSyncResult(
        tournament=tournament, added=added, removed=removed, kept_on_team=kept_on_team
    )


def ensure_tournament_with_signups(
    event: Event, phase: RosterPhase | None = None
) -> Tournament:
    """Self-heal before a tournament starts: create it if missing and sync its
    roster. Defaults to the start rule: starting from roll call rosters only
    confirmed players, because an approved player who never confirmed did not
    answer roll call; starting straight from signups rosters approved and
    confirmed players."""
    return sync_event_roster(event, phase or start_phase(event)).tournament
