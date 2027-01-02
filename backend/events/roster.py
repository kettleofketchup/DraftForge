from dataclasses import dataclass
from enum import StrEnum

from django.db.models import Q

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from tournament.models import Tournament


class RosterPhase(StrEnum):
    SIGNUPS = "signups"
    ROLL_CALL = "roll_call"
    START_FROM_SIGNUPS = "start_from_signups"


_CONFIRMED_ONLY: frozenset[SignupStatus] = frozenset({SignupStatus.CONFIRMED})
_APPROVED_AND_CONFIRMED: frozenset[SignupStatus] = frozenset(
    {SignupStatus.APPROVED, SignupStatus.CONFIRMED}
)
_DROPPED: frozenset[SignupStatus] = frozenset({SignupStatus.DROPPED})


@dataclass(frozen=True)
class RosterSyncResult:
    tournament: Tournament
    added: list[CustomUser]
    removed: list[CustomUser]
    kept_on_team: list[CustomUser]


def roster_phase(event: Event) -> RosterPhase:
    if event.state == EventState.ROLL_CALL:
        return RosterPhase.ROLL_CALL
    return RosterPhase.SIGNUPS


def start_phase(event: Event) -> RosterPhase:
    """Phase whose rule decides the roster when the tournament starts."""
    if event.state == EventState.ROLL_CALL:
        return RosterPhase.ROLL_CALL
    return RosterPhase.START_FROM_SIGNUPS


def roster_statuses(
    event: Event, phase: RosterPhase | None = None
) -> frozenset[SignupStatus]:
    """Signup statuses that belong on the event's tournament roster in a phase."""
    phase = phase or roster_phase(event)
    if phase == RosterPhase.ROLL_CALL:
        return _CONFIRMED_ONLY
    if phase == RosterPhase.START_FROM_SIGNUPS:
        return _APPROVED_AND_CONFIRMED
    return _CONFIRMED_ONLY if event.roll_call_enabled else _APPROVED_AND_CONFIRMED


def leaving_statuses(
    event: Event, phase: RosterPhase | None = None
) -> frozenset[SignupStatus]:
    """Statuses that do not belong on the roster in a phase; DROPPED never does."""
    return (_APPROVED_AND_CONFIRMED - roster_statuses(event, phase)) | _DROPPED


def joins_roster(event: Event, status: str, phase: RosterPhase | None = None) -> bool:
    return status in roster_statuses(event, phase)


def team_bound_user_pks(tournament: Tournament) -> set[int]:
    """Members, captains and deputies of any team in the tournament.

    Removing one of them from ``tournament.users`` cascades into the team
    (member removal, captain succession, empty-team deletion), so roster
    writes leave them in place.
    """
    return set(
        CustomUser.objects.nocache()
        .filter(
            Q(teams_as_member__tournament=tournament)
            | Q(teams_as_captain__tournament=tournament)
            | Q(teams_as_deputy_captain__tournament=tournament)
        )
        .values_list("pk", flat=True)
        .distinct()
    )


def add_user_to_tournament(event: Event, user: CustomUser) -> None:
    """Add a user to the event's linked future tournament."""
    _add_to(event.tournament, user)


def remove_user_from_tournament(event: Event, user: CustomUser) -> None:
    """Remove a user from the event's linked future tournament."""
    _remove_from(event.tournament, user)


def _signup_tournament(signup: EventSignup) -> Tournament | None:
    """The signup's roster tournament when it has one, else the event's."""
    if signup.roster_id is not None and signup.event.roster_template is not None:
        roster = signup.roster
        if roster is not None and roster.tournament_id is not None:
            return roster.tournament
    return signup.event.tournament


def _roster_add_if_joins(signup: EventSignup) -> None:
    """Add the player when their status joins the roster in the current phase.
    Never removes: a status outside the roster leaves existing membership alone."""
    if joins_roster(signup.event, signup.status):
        _add_to(_signup_tournament(signup), signup.user)


def _roster_remove_if_left(signup: EventSignup) -> None:
    """Remove the player when their status no longer joins the roster. This
    is an explicit staff or player action, so it also drops them from their
    team; only the bulk sync in sync_event_roster keeps team members."""
    if joins_roster(signup.event, signup.status):
        return
    _remove_from(_signup_tournament(signup), signup.user)


def _add_to(tournament: Tournament | None, user: CustomUser) -> None:
    if tournament and tournament.state == "future":
        tournament.users.add(user)
        invalidate_obj(tournament)


def _remove_from(tournament: Tournament | None, user: CustomUser) -> None:
    if tournament and tournament.state == "future":
        tournament.users.remove(user)
        invalidate_obj(tournament)
