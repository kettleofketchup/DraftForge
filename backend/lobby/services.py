"""When a game gets a dota_lobby lobby, and what DraftForge asks dota_lobby for.

Runs in the Django process (it reads the ORM). Celery tasks reach it through
the internal API in lobby.views_internal.

A game is eligible for a lobby when all of these hold:

- DOTA_LOBBY_ENABLED is on and the tournament's `dota_lobby_mode` is not
  `off` (`auto` for automatic creation);
- the tournament is a Dota 2 tournament whose game mode dota_lobby can host
  (not "Custom Lobby");
- the game is `pending`, has both teams and has no active lobby;
- for automatic creation, the tournament is `in_progress`;
- every rostered player has a Steam account ID. A manual create may leave
  players without one out (`allow_missing`).

Sides start from the bracket slots: Game.radiant_team plays Radiant. The
teams actually sent are stored on the GameLobby, and only those are treated
as in-game sides.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, QuerySet

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser, GameType
from lobby import broadcast, refs, states
from lobby.models import GameLobby
from lobby.passwords import generate_password
from lobby.tasks import close_dota_lobby, create_dota_lobby
from org.models import Organization, OrgUser
from telemetry.logging import get_logger
from tournament.choices import DotaLobbyMode, GameMode
from tournament.models import Game, GameLineupRevision, Team, TeamState, Tournament
from tournament.models.game_lineup import LineupKind, LineupStatus
from tournament.permissions import event_tournament_admins
from tournament.services.game_lineup import LineupError, lock_game_lineup

log = get_logger(__name__)

MAX_TEAM_PLAYERS = 5
NAME_MAX_LENGTH = 64
TEAM_REF_PREFIX = "team-"
TV_DELAY_SECONDS = 120

# DraftForge game modes dota_lobby can host, by its mode names.
GAME_MODE_MAP = {
    GameMode.NORMAL: "ap",
    GameMode.CAPTAINS_MODE: "cm",
    GameMode.TURBO: "turbo",
}

# Lobby states in which the match has not started: the lobby can still be
# closed and recreated when the game's teams change.
PREGAME_STATES = frozenset(
    {
        states.REQUESTED,
        states.PENDING,
        states.CREATING,
        states.WAITING,
        states.READY,
    }
)
# dota_lobby flips teams only in these states.
FLIPPABLE_STATES = frozenset({states.WAITING, states.READY})

# A game whose latest lobby ended for one of these reasons gets a new one
# automatically. Any other ending (timed out, failed, refused) waits for an
# organizer to retry.
AUTO_RECREATE_REASONS = frozenset({"teams_changed"})
TEAMS_CHANGED = "teams_changed"
GAME_COMPLETED = "game_completed"

# How long one create attempt holds a `requested` row before the reconcile
# task may send it again. One attempt (three HTTP tries with their timeouts)
# fits well inside it.
CREATE_ATTEMPT_LEASE_SECONDS = 120


@dataclass(frozen=True)
class Eligibility:
    ok: bool
    code: str = ""
    details: dict[str, Any] = field(default_factory=dict)


def _fail(code: str, **details: Any) -> Eligibility:
    return Eligibility(False, code, details)


def is_enabled() -> bool:
    return bool(getattr(settings, "DOTA_LOBBY_ENABLED", False))


def external_ref_for(game_pk: int) -> str:
    return refs.build_external_ref(game_pk, settings.DOTA_LOBBY_REF_PREFIX)


def team_ref(team_pk: int) -> str:
    return f"{TEAM_REF_PREFIX}{team_pk}"


def parse_team_ref(ref: object) -> int | None:
    if not isinstance(ref, str) or not ref.startswith(TEAM_REF_PREFIX):
        return None
    tail = ref[len(TEAM_REF_PREFIX) :]
    return int(tail) if tail.isascii() and tail.isdigit() else None


def team_roster(team: Team) -> list[CustomUser]:
    """The team's members and its captain, by user pk."""
    users = {u.pk: u for u in team.members.all()}
    if team.captain_id and team.captain_id not in users:
        users[team.captain_id] = team.captain
    return [users[pk] for pk in sorted(users)]


@dataclass(frozen=True)
class SideRoster:
    """Who a lobby invites for one team: its pinned lineup state when the game
    has one, otherwise the live roster. `unavailable` lists pinned people whose
    accounts no longer exist."""

    team_pk: int
    name: str
    captain_id: int | None
    users: list[CustomUser]
    unavailable: list[int] = field(default_factory=list)


def pinned_state(game: Game, team_pk: int) -> TeamState | None:
    """The state the game's active lineup pinned for `team_pk`, if any."""
    if game.active_lineup_id is None:
        return None
    revision: GameLineupRevision = game.active_lineup
    for side in ("radiant", "dire"):
        if getattr(revision, f"{side}_team_identity_id") == team_pk:
            return getattr(revision, f"{side}_state")
    return None


def _pinned_roster(team_pk: int, state: TeamState) -> SideRoster:
    payload = state.payload
    captain_id = payload["captain_id"]
    ids = set(payload["member_ids"])
    if captain_id is not None:
        ids.add(captain_id)
    users = {u.pk: u for u in CustomUser.objects.filter(pk__in=ids)}
    ordered = sorted(ids)
    return SideRoster(
        team_pk,
        payload["name"],
        captain_id,
        [users[pk] for pk in ordered if pk in users],
        [pk for pk in ordered if pk not in users],
    )


def side_roster(game: Game, team: Team) -> SideRoster:
    state = pinned_state(game, team.pk)
    if state is not None:
        return _pinned_roster(team.pk, state)
    return SideRoster(team.pk, team.name, team.captain_id, team_roster(team))


def roster_players(roster: SideRoster) -> tuple[list[dict[str, Any]], list[int]]:
    """dota_lobby players for `roster`, and the user pks without a Steam account."""
    players: list[dict[str, Any]] = []
    missing: list[int] = list(roster.unavailable)
    for user in roster.users:
        if user.steam_account_id is None:
            missing.append(user.pk)
            continue
        player: dict[str, Any] = {"account_id": int(user.steam_account_id)}
        if user.pk == roster.captain_id:
            player["captain"] = True
        players.append(player)
    return players, sorted(missing)


def game_teams(game: Game) -> frozenset[int | None]:
    """The game's two teams, ignoring which slot each is in."""
    return frozenset({game.radiant_team_id, game.dire_team_id})


def lobby_teams(game_lobby: GameLobby) -> frozenset[int | None]:
    return frozenset({game_lobby.radiant_team_id, game_lobby.dire_team_id})


def active_lobby(game: Game) -> GameLobby | None:
    return game.lobbies.filter(ended=False).first()


def match_abandoned(game_lobby: GameLobby) -> bool:
    """The lobby's match started but will not produce a result.

    dota_lobby reported it unscored, or the lobby reached a terminal state
    after the match started without any scored result. The game goes back to
    `pending` (lobby.events.release_game) so organizers can request a new lobby.
    """
    if game_lobby.match_started_at is None and game_lobby.match_id is None:
        return False
    if game_lobby.provisional_scored is True:
        return False
    return (
        game_lobby.provisional_scored is False
        or game_lobby.state in states.SERVICE_TERMINAL_STATES
    )


def match_played(game_lobby: GameLobby) -> bool:
    """The lobby's match was played to a result, so a new lobby would replay it.

    A match that ended unscored, or was abandoned after it started, was not
    played to a result (see `match_abandoned`), so it may be retried.
    """
    return (
        game_lobby.state == states.FINISHED
        and game_lobby.provisional_scored is not False
        and not match_abandoned(game_lobby)
    )


def lobby_eligibility(
    game: Game,
    *,
    trigger: str = GameLobby.Trigger.AUTO,
    allow_missing: bool = False,
    replay: bool = False,
) -> Eligibility:
    """Whether `game` may get a new lobby now, and why not.

    `replay` (manual only) lets organizers host a match again after its lobby
    played it to a result, for example after resetting a disputed game.
    """
    if not is_enabled():
        return _fail("lobby_disabled")
    tournament = game.tournament
    if tournament is None:
        return _fail("no_tournament")
    if tournament.dota_lobby_mode == DotaLobbyMode.OFF:
        return _fail("lobby_mode_off")
    auto = trigger == GameLobby.Trigger.AUTO
    if auto and tournament.dota_lobby_mode != DotaLobbyMode.AUTO:
        return _fail("lobby_mode_manual")
    if tournament.game_type != GameType.DOTA2:
        return _fail("unsupported_game_type", game_type=tournament.game_type)
    if tournament.game_mode not in GAME_MODE_MAP:
        return _fail("unsupported_game_mode", game_mode=tournament.game_mode)
    if auto and tournament.state != "in_progress":
        return _fail("tournament_not_in_progress", state=tournament.state)
    if game.status != "pending":
        return _fail("game_not_pending", status=game.status)
    if not game.radiant_team_id or not game.dire_team_id:
        return _fail("teams_missing")
    if game.radiant_team_id == game.dire_team_id:
        return _fail("same_team")
    if game.lobbies.filter(ended=False).exists():
        return _fail("active_lobby_exists")
    latest = game.lobbies.order_by("-created_at", "-pk").first()
    if (
        latest is not None
        and not (replay and not auto)
        and match_played(latest)
        and lobby_teams(latest) == game_teams(game)
    ):
        # These teams already played this game in a lobby: organizers confirm
        # its result, or ask for a replay explicitly.
        return _fail("lobby_match_played", state=latest.state)
    if auto:
        if (
            latest is not None
            and latest.state_reason not in AUTO_RECREATE_REASONS
            and lobby_teams(latest) == game_teams(game)
        ):
            return _fail("lobby_already_requested", state=latest.state)

    missing: list[int] = []
    for team in (game.radiant_team, game.dire_team):
        players, team_missing = roster_players(side_roster(game, team))
        missing.extend(team_missing)
        if len(players) > MAX_TEAM_PLAYERS:
            return _fail("team_too_large", team_id=team.pk, players=len(players))
    if missing and not (allow_missing and not auto):
        return _fail("missing_steam_ids", user_ids=missing)
    return Eligibility(True)


def auto_eligible_games() -> list[Game]:
    """Pending games that should get a lobby automatically and have none."""
    if not is_enabled():
        return []
    candidates = (
        Game.objects.filter(
            tournament__dota_lobby_mode=DotaLobbyMode.AUTO,
            tournament__state="in_progress",
            tournament__game_type=GameType.DOTA2,
            tournament__game_mode__in=list(GAME_MODE_MAP),
            status="pending",
            radiant_team__isnull=False,
            dire_team__isnull=False,
        )
        .exclude(lobbies__ended=False)
        .select_related("tournament", "radiant_team", "dire_team")
        .order_by("pk")
    )
    return [g for g in candidates if lobby_eligibility(g).ok]


def lobby_name(game: Game, radiant: SideRoster, dire: SideRoster) -> str:
    name = f"{game.tournament.name} R{game.round}: {radiant.name} vs {dire.name}"
    return name[:NAME_MAX_LENGTH]


def _league_id(game: Game) -> int | None:
    tournament = game.tournament
    league_id = tournament.lobby_steam_league_id or tournament.linked_steam_league_id
    return int(league_id) if league_id else None


def _not_departed(
    users: QuerySet[CustomUser], org_id: int | None
) -> QuerySet[CustomUser]:
    if org_id is None:
        return users
    departed = OrgUser.objects.nocache().filter(
        organization_id=org_id, user_id=OuterRef("pk"), is_active=False
    )
    return users.filter(~Exists(departed))


def _staff_organization(tournament: Tournament) -> Organization | None:
    if tournament.league_id:
        return tournament.league.organization
    event = tournament.source_event.nocache().select_related("organization").first()
    return event.organization if event is not None else None


def lobby_admins(tournament: Tournament) -> list[int]:
    """Steam account IDs of the tournament's editors (can_edit_tournament),
    allowed admin commands in the lobby chat, such as cancelling a start.

    Site staff are left out: dota_lobby's own lobby.admins covers them.
    """
    org = _staff_organization(tournament)
    user_ids = set(
        event_tournament_admins([tournament.pk]).values_list("admin_user_id", flat=True)
    )
    if org is not None:
        if org.owner_id is not None:
            user_ids.add(org.owner_id)
        user_ids.update(org.admins.values_list("pk", flat=True))
        user_ids.update(
            _not_departed(org.staff.all(), org.pk).values_list("pk", flat=True)
        )
    league = tournament.league if tournament.league_id else None
    if league is not None:
        for role in (league.admins, league.staff):
            user_ids.update(
                _not_departed(role.all(), league.organization_id).values_list(
                    "pk", flat=True
                )
            )
    accounts = CustomUser.objects.filter(
        pk__in=user_ids, steam_account_id__isnull=False
    ).values_list("steam_account_id", flat=True)
    return sorted({int(a) for a in accounts})


def build_request(game: Game, game_lobby: GameLobby) -> dict[str, Any]:
    """The create body for `game_lobby`, without the password.

    Stored on the row, so every retry sends exactly the same request.
    """
    tournament = game.tournament
    radiant = side_roster(game, game.radiant_team)
    dire = side_roster(game, game.dire_team)
    teams: dict[str, Any] = {}
    for side, roster in (("radiant", radiant), ("dire", dire)):
        players, _missing = roster_players(roster)
        teams[side] = {
            "team_ref": team_ref(roster.team_pk),
            "name": roster.name[:NAME_MAX_LENGTH],
            "players": players,
        }
    body: dict[str, Any] = {
        "external_ref": game_lobby.external_ref,
        "name": lobby_name(game, radiant, dire),
        "teams": teams,
        "game_mode": GAME_MODE_MAP[tournament.game_mode],
        "launch": tournament.dota_lobby_launch,
        "tv_delay_seconds": TV_DELAY_SECONDS,
        "kick_strangers": True,
        "admins": lobby_admins(tournament),
        "metadata": {
            "draftforge_game_id": str(game.pk),
            "tournament_id": str(tournament.pk),
            "round": str(game.round),
            "game_lobby_id": str(game_lobby.pk),
        },
    }
    league_id = _league_id(game)
    if league_id:
        body["league_id"] = league_id
    region = tournament.dota_lobby_region or settings.DOTA_LOBBY_REGION
    if region:
        body["region"] = region
    return body


def create_body(game_lobby: GameLobby) -> dict[str, Any]:
    """The stored request plus the lobby's password: what Celery sends."""
    return {**game_lobby.request, "password": game_lobby.password}


def _tournament_password(tournament: Tournament) -> str:
    """The tournament's lobby password, generated and stored if it has none.

    Tournaments get one from their event or when lobbies are enabled; this
    only heals a row that predates that (or was written with .update()).
    """
    if tournament.dota_lobby_password:
        return tournament.dota_lobby_password
    password = generate_password()
    Tournament.objects.filter(pk=tournament.pk).update(dota_lobby_password=password)
    tournament.dota_lobby_password = password
    invalidate_after_commit(tournament)
    return password


@dataclass(frozen=True)
class Claim:
    game_lobby: GameLobby | None
    created: bool
    eligibility: Eligibility


def claim_lobby(
    game_pk: int,
    *,
    trigger: str = GameLobby.Trigger.AUTO,
    user_id: int | None = None,
    allow_missing: bool = False,
    replay: bool = False,
    game_lobby_id: int | None = None,
) -> Claim:
    """The game's active lobby, or a new `requested` row when it may have one.

    With `game_lobby_id` (a create retrying for a row it already holds) it
    is that row only, while it has not ended: a row an organizer closed is
    never replaced by the retry of its own create (`lobby_ended`).

    Locks the game, so two claims for one game never both create a row.
    """
    with transaction.atomic():
        game = (
            Game.objects.select_for_update()
            .select_related("tournament", "radiant_team", "dire_team")
            .get(pk=game_pk)
        )
        if game_lobby_id is not None:
            row = game.lobbies.filter(pk=game_lobby_id).first()
            if row is None or row.ended:
                return Claim(
                    None,
                    False,
                    _fail("lobby_ended", state=row.state if row else None),
                )
            return Claim(row, False, Eligibility(True))
        existing = active_lobby(game)
        if existing is not None:
            return Claim(existing, False, Eligibility(True))
        eligibility = lobby_eligibility(
            game, trigger=trigger, allow_missing=allow_missing, replay=replay
        )
        if not eligibility.ok:
            return Claim(None, False, eligibility)
        try:
            with transaction.atomic():
                game_lobby = GameLobby.objects.create(
                    game=game,
                    external_ref=external_ref_for(game.pk),
                    trigger=trigger,
                    requested_by_id=user_id,
                    radiant_team=game.radiant_team,
                    dire_team=game.dire_team,
                    league_id=_league_id(game),
                    # Read under the game's lock (select_for_update bypasses
                    # the cache), so a just-changed event password is the one
                    # used.
                    password=_tournament_password(game.tournament),
                )
                # After the row exists, so the game save this makes sees the
                # game's lobby and queues no second create.
                pin_lobby_lineup(game, user_id=user_id)
        except LineupError as exc:
            log.warning(
                "lobby_lineup_lock_refused",
                system="lobby",
                subsystem="services",
                game_id=game.pk,
                code=exc.code,
            )
            return Claim(None, False, _fail(exc.code))
        game_lobby.request = build_request(game, game_lobby)
        game_lobby.save(update_fields=["request"])
        return Claim(game_lobby, True, eligibility)


def pin_lobby_lineup(game: Game, *, user_id: int | None) -> None:
    """Lock the game's lineup before its invitation is built, so the stored
    request and the intended lineup agree. A matching earlier lock is reused.
    A game whose earlier lineup is unknown is not locked here: it keeps its
    live roster until staff record the lineup with a correction.

    Raises LineupError when the lineup cannot be locked.
    """
    if game.historical_lineup_status == LineupStatus.UNKNOWN_PRE_ROLLOUT:
        return
    revision = lock_game_lineup(
        game.pk,
        expected_version=game.lineup_version,
        actor_id=user_id,
        kind=LineupKind.LOBBY_LOCK,
    )
    game.active_lineup = revision
    game.lineup_version = revision.version
    game.historical_lineup_status = LineupStatus.LOCKED


def end_locally(game_lobby: GameLobby, reason: str) -> None:
    """Mark a lobby ended in DraftForge before dota_lobby has closed it.

    The caller closes it in dota_lobby. The row stops counting as the game's
    active lobby at once, so a replacement can be requested. It stays
    `close_pending` until dota_lobby confirms the close whenever dota_lobby
    may hold a lobby for it: one it accepted, or a create that was sent
    (`next_attempt_at` is set) and whose answer may have been lost.
    """
    game_lobby.state = states.CLOSED
    game_lobby.state_reason = reason
    game_lobby.close_pending = bool(game_lobby.lobby_id or game_lobby.next_attempt_at)
    game_lobby.save(
        update_fields=["state", "state_reason", "close_pending", "updated_at"]
    )


def desired_radiant_team_id(game: Game) -> int | None:
    """The team the completed hero draft put on Radiant, if there is one."""
    herodraft = getattr(game, "herodraft", None)
    if herodraft is None or herodraft.state != "completed":
        return None
    for draft_team in herodraft.draft_teams.all():
        if draft_team.is_radiant:
            return draft_team.tournament_team_id
    return None


def wants_flip(game_lobby: GameLobby) -> bool:
    """True when the hero draft's side choice contradicts the sides sent."""
    if game_lobby.state not in FLIPPABLE_STATES or not game_lobby.lobby_id:
        return False
    wanted = desired_radiant_team_id(game_lobby.game)
    if wanted is None or game_lobby.radiant_team_id is None:
        return False
    return wanted != game_lobby.radiant_team_id and wanted == game_lobby.dire_team_id


def queue_create(
    game: Game,
    *,
    user_id: int | None = None,
    allow_missing: bool = False,
    replay: bool = False,
) -> Eligibility:
    """Manual create (organizer action): claim the row now, send it in Celery.

    The `requested` row exists before the task runs, and the task carries its
    ID through every retry. Closing the row therefore stops the create: the
    task's next claim answers `lobby_ended` instead of making a new row.
    """
    claim = claim_lobby(
        game.pk,
        trigger=GameLobby.Trigger.MANUAL,
        user_id=user_id,
        allow_missing=allow_missing,
        replay=replay,
    )
    if claim.game_lobby is None:
        return claim.eligibility
    if not claim.created:
        return _fail("active_lobby_exists", state=claim.game_lobby.state)

    game_pk, pk = game.pk, claim.game_lobby.pk
    broadcast.lobby_changed_on_commit(claim.game_lobby, bracket_changed=False)
    transaction.on_commit(
        lambda: create_dota_lobby.delay(
            game_pk,
            trigger=GameLobby.Trigger.MANUAL,
            user_id=user_id,
            allow_missing=allow_missing,
            game_lobby_id=pk,
        )
    )
    return claim.eligibility


def close_lobby(game_lobby: GameLobby, reason: str) -> bool:
    """End a lobby that has not started and close it in dota_lobby.

    False when the match is already under way: dota_lobby ends such a lobby
    with the match. The close runs in Celery; until dota_lobby confirms it
    the row stays `close_pending` and the reconcile task tries again.
    """
    if game_lobby.ended or game_lobby.state not in PREGAME_STATES:
        return False
    end_locally(game_lobby, reason)
    if game_lobby.close_pending:
        pk, lobby_id = game_lobby.pk, game_lobby.lobby_id or ""
        transaction.on_commit(lambda: close_dota_lobby.delay(pk, lobby_id))
    return True
