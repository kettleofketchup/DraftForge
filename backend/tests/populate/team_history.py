"""Populate the immutable team history E2E fixture (key ``immutable-team-history``).

Everything goes through the supported services: snake rounds 1-2 are imported
without history (``import_uncaptured_rounds``), picks 3-4 are committed with
``commit_draft_pick``, game lineups are locked with ``lock_game_lineup`` and
the later roster, leadership, name and rating changes use the team management,
org MMR and routed deletion paths.

Three tournaments, so the two specs never reset each other's data:

- draft scope: the main draft tournament and a restarted draft (two runs);
- lineups scope: a game locked as v1 before its teams changed, and a completed
  game imported as unknown before rollout.

``team_history_test_data`` is the lookup the specs read.
"""

from collections.abc import Callable
from datetime import date
from typing import Any, Final

from django.db import transaction

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from common.game import GameType
from draft.models import Draft, DraftHistoryRun, DraftRound, TeamDraftState
from draft.services.team_history import commit_draft_pick, import_uncaptured_rounds
from draft.services.team_reset import reset_draft_teams
from league.models import League
from org.mmr import set_org_mmr
from org.models import Organization, OrgUser
from tests.populate.utils import ensure_league_user, ensure_org_user
from tournament.models import Game, Team, TeamState, Tournament
from tournament.models.game_lineup import LineupStatus
from tournament.models.team_log import TeamLogVia
from tournament.services import team_management
from tournament.services.game_lineup import lock_game_lineup
from user.models import PositionsModel

TEAM_HISTORY_KEY: Final[str] = "immutable-team-history"
TEAM_HISTORY_ORG_NAME: Final[str] = "Team History Org"
TEAM_HISTORY_LEAGUE_NAME: Final[str] = "Team History League"
TEAM_HISTORY_STEAM_LEAGUE_ID: Final[int] = 17980
TEAM_HISTORY_TOURNAMENT_NAME: Final[str] = "Immutable Team History Tournament"
TEAM_HISTORY_RESTART_TOURNAMENT_NAME: Final[str] = (
    "Immutable Team History Restart Tournament"
)
TEAM_HISTORY_LINEUP_TOURNAMENT_NAME: Final[str] = (
    "Immutable Team History Lineup Tournament"
)
SCOPE_DRAFT: Final[str] = "draft"
SCOPE_LINEUPS: Final[str] = "lineups"
SCOPES: Final[frozenset[str]] = frozenset({SCOPE_DRAFT, SCOPE_LINEUPS})
LINEUP_NAMES: Final[tuple[str, ...]] = (
    "Lineup Alpha",
    "Lineup Bravo",
    "Lineup Charlie",
)
RENAMED_LINEUP_ALPHA: Final[str] = "Lineup Alpha Renamed"
TEAM_HISTORY_USER_PREFIX: Final[str] = "th_"
TEAM_HISTORY_REASON: Final[str] = "Fixture: roster changed after the lineup lock."

ORIGINAL_NAMES: Final[tuple[str, ...]] = (
    "History Alpha",
    "History Bravo",
    "History Charlie",
    "History Delta, Whose Recorded Team Name Wraps Across Several Lines",
)
RENAMED_ALPHA: Final[str] = "History Alpha Renamed"
SNAKE_ORDER: Final[tuple[int, ...]] = (0, 1, 2, 3, 3, 2, 1, 0, 0, 1, 2, 3, 3, 2, 1, 0)
LEGACY_PICKS: Final[int] = 2

CAPTAIN_MMR: Final[int] = 5000
PLAYER_MMR_BASE: Final[int] = 3000
RATING_BUMP: Final[int] = 1500
POOL_RATING_BUMP: Final[int] = 700
POOL_RATED_INDEX: Final[int] = 5
LONG_CAPTAIN_INDEX: Final[int] = 3
LONG_CAPTAIN_NAME: Final[str] = "TH Captain 4 With A Display Name Long Enough To Wrap"
# Deleted and recreated on every reset: fixed pks keep repeated resets from
# walking the user pk sequence into other fixtures' explicit ranges.
DEPARTED_PKS: Final[tuple[int, int]] = (9500, 9501)


def _player_mmr(index: int) -> int:
    return PLAYER_MMR_BASE + 100 * index


def _user(suffix: str, nickname: str, pk: int | None = None) -> CustomUser:
    username = f"{TEAM_HISTORY_USER_PREFIX}{suffix}"
    user = CustomUser.objects.filter(username=username).first()
    if user is None:
        user = CustomUser(
            pk=pk, username=username, positions=PositionsModel.objects.create()
        )
        user.set_unusable_password()
    user.nickname = nickname
    user.save()
    return user


def _org_and_league(staff: CustomUser) -> tuple[Organization, League]:
    org, _ = Organization.objects.update_or_create(
        name=TEAM_HISTORY_ORG_NAME,
        defaults={
            "description": "Isolated organization for the team history E2E tests.",
            "logo": "",
            "timezone": "America/New_York",
        },
    )
    org.admins.add(staff)
    invalidate_obj(org)
    league, _ = League.objects.update_or_create(
        steam_league_id=TEAM_HISTORY_STEAM_LEAGUE_ID,
        defaults={"name": TEAM_HISTORY_LEAGUE_NAME, "organization": org},
    )
    return org, league


def _rate(org: Organization, league: League, user: CustomUser, mmr: int) -> None:
    org_user = ensure_org_user(user, org, mmr=mmr)
    ensure_league_user(user, org_user, league)


def _delete_tournaments(names: tuple[str, ...]) -> None:
    Tournament.objects.nocache().filter(name__in=names).delete()


def _tournament(name: str, league: League) -> Tournament:
    return Tournament.objects.create(
        name=name,
        date_played=date.today(),
        state="in_progress",
        tournament_type="double_elimination",
        league=league,
        steam_league_id=TEAM_HISTORY_STEAM_LEAGUE_ID,
    )


def _team(tournament: Tournament, name: str, captain: CustomUser, order: int) -> Team:
    return Team.objects.create(
        tournament=tournament, name=name, captain=captain, draft_order=order
    )


def _change(staff: CustomUser, fn: Any, team: Team, *args: Any) -> None:
    fn(
        Team.objects.nocache().get(pk=team.pk),
        *args,
        actor=staff,
        via=TeamLogVia.WEB,
        reason=TEAM_HISTORY_REASON,
    )


def _bump_rating(org: Organization, user: CustomUser, mmr: int) -> None:
    set_org_mmr(
        OrgUser.objects.get(user=user, organization=org),
        int(GameType.DOTA2),
        mmr,
        mark_verified=False,
    )


def _build_main(org: Organization, league: League, staff: CustomUser) -> None:
    captains = [
        _user(
            f"captain_{n}",
            LONG_CAPTAIN_NAME if n - 1 == LONG_CAPTAIN_INDEX else f"TH Captain {n}",
        )
        for n in range(1, 5)
    ]
    players = [_user(f"player_{n}", f"TH Player {n}") for n in range(1, 9)]
    standin = _user("standin", "TH Standin")
    departed = _user("departed", "TH Departed", pk=DEPARTED_PKS[0])
    for captain in captains:
        _rate(org, league, captain, CAPTAIN_MMR)
    for index, player in enumerate(players):
        _rate(org, league, player, _player_mmr(index))
    _rate(org, league, standin, PLAYER_MMR_BASE)
    _rate(org, league, departed, PLAYER_MMR_BASE)

    tournament = _tournament(TEAM_HISTORY_TOURNAMENT_NAME, league)
    tournament.users.add(*captains, *players, standin, departed)
    teams = [
        _team(tournament, name, captain, order)
        for order, (name, captain) in enumerate(
            zip(ORIGINAL_NAMES, captains, strict=True), start=1
        )
    ]
    alpha, bravo, charlie, delta = teams
    alpha.members.set([captains[0], players[0]])
    alpha.deputy_captain = players[0]
    alpha.save(update_fields=["deputy_captain"])
    bravo.members.set([captains[1], players[1], departed])
    charlie.members.set([captains[2]])
    delta.members.set([captains[3]])

    draft = Draft.objects.create(tournament=tournament, draft_style="snake")
    rows: list[dict[str, Any]] = [
        {
            "captain": teams[team_index].captain,
            "drafting_team": teams[team_index],
            "pick_number": index + 1,
            "pick_phase": index // len(teams) + 1,
            "choice": players[index] if index < LEGACY_PICKS else None,
        }
        for index, team_index in enumerate(SNAKE_ORDER)
    ]
    rounds = import_uncaptured_rounds(draft, rows)
    draft.state = TeamDraftState.DRAFTING
    draft.save(update_fields=["state"])
    commit_draft_pick(rounds[2].pk, players[2].pk)
    commit_draft_pick(rounds[3].pk, players[3].pk)

    _change(staff, team_management.rename, alpha, RENAMED_ALPHA)
    _change(staff, team_management.set_captain, alpha, players[0])
    _change(staff, team_management.set_deputy, alpha, captains[0])
    _change(staff, team_management.add_standin, charlie, standin)
    _change(staff, team_management.sub_in, charlie, standin, players[2])
    _change(staff, team_management.mark_dropout, delta, players[3])
    _bump_rating(org, players[1], _player_mmr(1) + RATING_BUMP)
    _bump_rating(
        org,
        players[POOL_RATED_INDEX],
        _player_mmr(POOL_RATED_INDEX) + POOL_RATING_BUMP,
    )
    CustomUser.objects.filter(pk=departed.pk).delete()


def _build_restart(org: Organization, league: League, staff: CustomUser) -> None:
    captains = [
        _user(f"restart_captain_{n}", f"TH Restart Captain {n}") for n in (1, 2)
    ]
    pool = [_user(f"restart_player_{n}", f"TH Restart Player {n}") for n in range(1, 9)]
    for user in (*captains, *pool):
        _rate(org, league, user, PLAYER_MMR_BASE)
    tournament = _tournament(TEAM_HISTORY_RESTART_TOURNAMENT_NAME, league)
    tournament.users.add(*captains, *pool)
    for order, captain in enumerate(captains, start=1):
        _team(tournament, f"Restart Team {order}", captain, order).members.set(
            [captain]
        )
    draft = Draft.objects.create(tournament=tournament, draft_style="snake")
    draft.build_rounds(actor_id=staff.pk)
    first = draft.draft_rounds.nocache().order_by("pick_number").first()
    commit_draft_pick(first.pk, pool[0].pk)

    with transaction.atomic():
        locked = Tournament.objects.select_for_update().nocache().get(pk=tournament.pk)
        reset_draft_teams(locked, force=False)
        draft = Draft.objects.nocache().get(pk=draft.pk)
        draft.build_rounds(actor_id=staff.pk)
    first = draft.draft_rounds.nocache().order_by("pick_number").first()
    commit_draft_pick(first.pk, pool[1].pk)
    draft = Draft.objects.nocache().get(pk=draft.pk)
    draft.state = TeamDraftState.DRAFTING
    draft.save(update_fields=["state"])


def _build_lineups(org: Organization, league: League, staff: CustomUser) -> None:
    captains = [
        _user(f"lineup_captain_{n}", f"TH Lineup Captain {n}") for n in (1, 2, 3)
    ]
    players = [_user(f"lineup_player_{n}", f"TH Lineup Player {n}") for n in (1, 2, 3)]
    departed = _user("lineup_departed", "TH Lineup Departed", pk=DEPARTED_PKS[1])
    for user in captains:
        _rate(org, league, user, CAPTAIN_MMR)
    for index, user in enumerate(players):
        _rate(org, league, user, _player_mmr(index))
    _rate(org, league, departed, PLAYER_MMR_BASE)
    tournament = _tournament(TEAM_HISTORY_LINEUP_TOURNAMENT_NAME, league)
    tournament.users.add(*captains, *players, departed)
    alpha, bravo, charlie = (
        _team(tournament, name, captain, order)
        for order, (name, captain) in enumerate(
            zip(LINEUP_NAMES, captains, strict=True), start=1
        )
    )
    alpha.members.set([captains[0], players[0]])
    bravo.members.set([captains[1], players[1], departed])
    charlie.members.set([captains[2], players[2]])

    locked = Game.objects.create(
        tournament=tournament,
        round=1,
        bracket_type="winners",
        position=0,
        elimination_type="double",
        radiant_team=alpha,
        dire_team=bravo,
        status="pending",
    )
    lock_game_lineup(locked.pk, expected_version=0, actor_id=staff.pk)
    Game.objects.create(
        tournament=tournament,
        round=1,
        bracket_type="winners",
        position=1,
        elimination_type="double",
        radiant_team=bravo,
        dire_team=charlie,
        winning_team=bravo,
        status="completed",
        historical_lineup_status=LineupStatus.UNKNOWN_PRE_ROLLOUT,
    )

    _change(staff, team_management.rename, alpha, RENAMED_LINEUP_ALPHA)
    _change(staff, team_management.set_captain, alpha, players[0])
    _bump_rating(org, players[1], _player_mmr(1) + RATING_BUMP)
    CustomUser.objects.filter(pk=departed.pk).delete()


Builder = Callable[[Organization, League, CustomUser], None]


@transaction.atomic
def populate_team_history_data(
    force: bool = False, scopes: frozenset[str] = SCOPES
) -> Tournament:
    """Build the fixture tournaments; ``force`` rebuilds the given ``scopes``."""
    if not scopes <= SCOPES:
        raise ValueError(f"Unknown team history scopes: {sorted(scopes - SCOPES)}")
    builders: dict[str, tuple[tuple[str, ...], tuple[Builder, ...]]] = {
        SCOPE_DRAFT: (
            (TEAM_HISTORY_TOURNAMENT_NAME, TEAM_HISTORY_RESTART_TOURNAMENT_NAME),
            (_build_main, _build_restart),
        ),
        SCOPE_LINEUPS: ((TEAM_HISTORY_LINEUP_TOURNAMENT_NAME,), (_build_lineups,)),
    }
    stale = [
        scope
        for scope in sorted(scopes)
        if force
        or Tournament.objects.nocache().filter(name__in=builders[scope][0]).count()
        != len(builders[scope][0])
    ]
    if stale:
        print("  Populating immutable team history E2E data...")
        staff = _user("staff", "TH Staff")
        _user("viewer", "TH Viewer")
        org, league = _org_and_league(staff)
        ensure_org_user(staff, org)
        for scope in stale:
            names, steps = builders[scope]
            _delete_tournaments(names)
            for step in steps:
                step(org, league, staff)
    return Tournament.objects.nocache().get(name=TEAM_HISTORY_TOURNAMENT_NAME)


def _departed_pk(team_id: int) -> int | None:
    recorded: set[int] = set()
    for payload in TeamState.objects.filter(team_identity_id=team_id).values_list(
        "payload", flat=True
    ):
        recorded.update(payload["member_ids"])
    existing = set(
        CustomUser.objects.filter(pk__in=recorded).values_list("pk", flat=True)
    )
    missing = sorted(recorded - existing)
    return missing[0] if missing else None


def _teams_by_order(tournament: Tournament, keys: tuple[str, ...]) -> dict[str, int]:
    return {
        keys[team.draft_order - 1]: team.pk
        for team in Team.objects.nocache().filter(tournament=tournament)
    }


def team_history_test_data() -> dict[str, Any]:
    """The fixture's stable IDs, read back from the database."""
    main = Tournament.objects.nocache().get(name=TEAM_HISTORY_TOURNAMENT_NAME)
    restart = Tournament.objects.nocache().get(
        name=TEAM_HISTORY_RESTART_TOURNAMENT_NAME
    )
    lineup = Tournament.objects.nocache().get(name=TEAM_HISTORY_LINEUP_TOURNAMENT_NAME)
    draft = Draft.objects.nocache().get(tournament=main)
    restart_draft = Draft.objects.nocache().get(tournament=restart)
    keys = ("alpha", "bravo", "charlie", "delta")
    teams = _teams_by_order(main, keys)
    lineup_teams = _teams_by_order(lineup, keys[:3])
    rounds = list(
        DraftRound.objects.nocache()
        .filter(draft=draft)
        .order_by("pick_number")
        .values_list("pk", flat=True)
    )
    checkpoints = {
        f"pick_{r.pick_number}": str(r.committed_checkpoint_id)
        for r in DraftRound.objects.nocache().filter(
            draft=draft, committed_checkpoint__isnull=False
        )
    }
    locked_game = Game.objects.nocache().get(tournament=lineup, position=0)
    unknown_game = Game.objects.nocache().get(tournament=lineup, position=1)
    users = {
        u.username.removeprefix(TEAM_HISTORY_USER_PREFIX): u.pk
        for u in CustomUser.objects.filter(
            username__startswith=TEAM_HISTORY_USER_PREFIX
        )
    }
    return {
        "key": TEAM_HISTORY_KEY,
        "staff_pk": users["staff"],
        "viewer_pk": users["viewer"],
        "tournament_pk": main.pk,
        "draft_pk": draft.pk,
        "run_id": str(draft.active_run_id),
        "checkpoints": checkpoints,
        "legacy_round_pks": rounds[:LEGACY_PICKS],
        "teams": teams,
        "original_names": dict(zip(keys, ORIGINAL_NAMES, strict=True)),
        "renamed_alpha": RENAMED_ALPHA,
        "original_alpha": {
            "captain_pk": users["captain_1"],
            "deputy_pk": users["player_1"],
        },
        "current_alpha": {
            "captain_pk": users["player_1"],
            "deputy_pk": users["captain_1"],
        },
        "rated_pk": users["player_2"],
        "original_mmr": _player_mmr(1),
        "current_mmr": _player_mmr(1) + RATING_BUMP,
        "pool_rated_pk": users[f"player_{POOL_RATED_INDEX + 1}"],
        "pool_original_mmr": _player_mmr(POOL_RATED_INDEX),
        "pool_current_mmr": _player_mmr(POOL_RATED_INDEX) + POOL_RATING_BUMP,
        "long_names": {
            "team": ORIGINAL_NAMES[LONG_CAPTAIN_INDEX],
            "captain": LONG_CAPTAIN_NAME,
            "captain_pk": users[f"captain_{LONG_CAPTAIN_INDEX + 1}"],
        },
        "substituted_out_pk": users["player_3"],
        "substitute_pk": users["standin"],
        "dropped_out_pk": users["player_4"],
        "departed_pk": _departed_pk(teams["bravo"]),
        "restart": {
            "tournament_pk": restart.pk,
            "draft_pk": restart_draft.pk,
            "run_ids": [
                str(run_id)
                for run_id in DraftHistoryRun.objects.filter(
                    draft_identity_id=restart_draft.pk
                )
                .order_by("recorded_at")
                .values_list("pk", flat=True)
            ],
            "repick_pk": users["restart_player_3"],
            "first_round_pk": DraftRound.objects.nocache()
            .filter(draft=restart_draft)
            .order_by("pick_number")
            .values_list("pk", flat=True)
            .first(),
        },
        "lineups": {
            "tournament_pk": lineup.pk,
            "teams": lineup_teams,
            "original_names": dict(zip(keys[:3], LINEUP_NAMES, strict=True)),
            "renamed_alpha": RENAMED_LINEUP_ALPHA,
            "original_alpha_captain_pk": users["lineup_captain_1"],
            "current_alpha_captain_pk": users["lineup_player_1"],
            "captain_pk": users["lineup_captain_2"],
            "departed_pk": _departed_pk(lineup_teams["bravo"]),
            "locked_game_pk": locked_game.pk,
            "locked_revision_id": str(locked_game.active_lineup_id),
            "unknown_game_pk": unknown_game.pk,
        },
    }
