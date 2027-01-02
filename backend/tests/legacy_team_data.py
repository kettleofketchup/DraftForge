import json

from app.models import CustomUser
from common.cache_utils import invalidate_model, invalidate_obj
from draft.models import DraftCheckpoint, DraftRound
from tests.immutable_history import validate_test_connection
from tournament.models import Team


def _execute(team: Team, sql: str, params: list[object]) -> None:
    connection = validate_test_connection(team._state.db or "default")
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
    invalidate_obj(team)
    invalidate_model(Team.members.through)


def legacy_set_captain(team: Team, user: CustomUser) -> None:
    _execute(
        team, "UPDATE app_team SET captain_id = %s WHERE id = %s", [user.pk, team.pk]
    )


def legacy_set_deputy(
    team: Team, user: CustomUser | None, *, require_non_member: bool = False
) -> None:
    if (
        require_non_member
        and user is not None
        and team.members.nocache().filter(pk=user.pk).exists()
    ):
        raise ValueError("Legacy deputy fixture expects a non-member.")
    _execute(
        team,
        "UPDATE app_team SET deputy_captain_id = %s WHERE id = %s",
        [user.pk if user is not None else None, team.pk],
    )


def legacy_rename(team: Team, name: str) -> None:
    _execute(team, "UPDATE app_team SET name = %s WHERE id = %s", [name, team.pk])


def legacy_deputy_is_captain(team: Team) -> None:
    _execute(
        team,
        "UPDATE app_team SET deputy_captain_id = captain_id WHERE id = %s",
        [team.pk],
    )


def legacy_remove_member(team: Team, user: CustomUser) -> None:
    _execute(
        team,
        "DELETE FROM app_team_members WHERE team_id = %s AND customuser_id = %s",
        [team.pk, user.pk],
    )


def legacy_uncaptured_team(name: str, *, using: str = "default") -> Team:
    connection = validate_test_connection(using)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO app_team (name, current_points, draft_order, draft_is_ready, draft_is_connected, draft_has_connected) VALUES (%s, 0, 0, 0, 0, 0)",
            [name],
        )
        team_id = cursor.lastrowid
    return Team.objects.using(using).nocache().get(pk=team_id)


def legacy_add_member(team: Team, user: CustomUser) -> None:
    _execute(
        team,
        "INSERT INTO app_team_members (team_id, customuser_id) VALUES (%s, %s)",
        [team.pk, user.pk],
    )


_LEGACY_ROUND_COLUMNS: frozenset[str] = frozenset(
    {
        "captain_id",
        "choice_id",
        "drafting_team_id",
        "pick_number",
        "pick_phase",
        "was_tie",
        "tie_roll_data",
    }
)


def legacy_round_facts(draft_round: DraftRound, **facts: object) -> None:
    """Write round facts with no recorded history, as rows from before rollout."""
    if not facts or not set(facts) <= _LEGACY_ROUND_COLUMNS:
        raise ValueError("Unsupported legacy round facts.")
    using = draft_round._state.db or "default"
    connection = validate_test_connection(using)
    if (
        DraftRound.objects.using(using)
        .nocache()
        .filter(pk=draft_round.pk, committed_checkpoint__isnull=False)
        .exists()
        or DraftCheckpoint.objects.using(using).filter(round_id=draft_round.pk).exists()
    ):
        raise ValueError("Round is referenced by recorded draft history.")
    columns = sorted(facts)
    values = [
        json.dumps(facts[c])
        if c == "tie_roll_data" and facts[c] is not None
        else facts[c]
        for c in columns
    ]
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE app_draftround SET "
            + ", ".join(f"{connection.ops.quote_name(c)} = %s" for c in columns)
            + " WHERE id = %s",
            [*values, draft_round.pk],
        )
    for column in columns:
        setattr(draft_round, column, facts[column])
    draft_round._remember_loaded()
    invalidate_obj(draft_round)
    invalidate_model(DraftRound)


def legacy_round_choice(draft_round: DraftRound, user: CustomUser | None) -> None:
    legacy_round_facts(draft_round, choice_id=user.pk if user is not None else None)


def legacy_round(**fields: object) -> DraftRound:
    """Create a round; a ``choice`` is written as an uncaptured legacy pick."""
    choice = fields.pop("choice", None)
    draft_round = DraftRound.objects.create(**fields)
    if choice is not None:
        legacy_round_choice(draft_round, choice)
    return draft_round
