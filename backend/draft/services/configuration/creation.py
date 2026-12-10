"""Atomic, owner-aware hero draft construction."""

from django.db import transaction

from draft.catalogs.validation import ConfigurationError
from draft.models import DraftTeam, HeroDraft, HeroDraftState
from draft.services.configuration.resolution import configuration_for_new_game
from draft.services.hero_chat import seed_draft_memberships
from tournament.models import Game


class DraftCreationError(ConfigurationError):
    pass


def create_draft_for_game(game_id: int) -> HeroDraft:
    with transaction.atomic():
        game = (
            Game.objects.nocache()
            .select_for_update(of=("self",))
            .select_related("tournament", "radiant_team", "dire_team")
            .get(pk=game_id)
        )
        existing = HeroDraft.objects.nocache().filter(game_id=game_id).first()
        if existing is not None:
            return existing

        teams = (game.radiant_team, game.dire_team)
        if any(team is None for team in teams):
            raise DraftCreationError(
                "game_teams_missing",
                "Game must have both radiant and dire teams assigned",
            )
        if any(team.captain_id is None for team in teams):
            raise DraftCreationError(
                "game_captains_missing", "Both teams must have captains assigned"
            )
        if game.tournament_id is not None and any(
            team.tournament_id != game.tournament_id for team in teams
        ):
            raise DraftCreationError(
                "game_team_tournament_mismatch",
                "Game teams must belong to the game's tournament",
            )
        config = configuration_for_new_game(game)
        draft = HeroDraft(
            game=game,
            state=HeroDraftState.WAITING_FOR_CAPTAINS,
            draft_config=config.model_dump(mode="json"),
        )
        reserve = draft.snapshot_timer_options(game.tournament)
        draft.save()
        for team in teams:
            DraftTeam.objects.create(
                draft=draft, tournament_team=team, reserve_time_remaining=reserve
            )
        seed_draft_memberships(draft)
        return draft
