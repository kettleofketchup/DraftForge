from typing import Any

from rest_framework import serializers

from tournament.models import Game, Team, Tournament
from tournament.serializers.game_lineup import (
    lineup_reader,
    lineup_summary,
    live_team_ids,
)
from tournament.serializers.team import TeamSerializerForTournament, TeamSerializerSlim
from user.serializers import TournamentUserSerializer


class GameLineupFieldsMixin(serializers.Serializer):
    """Pinned lineup display sides plus the live team IDs used for editing."""

    lineup = serializers.SerializerMethodField()
    live_team_ids = serializers.SerializerMethodField()

    def get_lineup(self, obj: Game) -> dict[str, Any]:
        return lineup_summary(obj, lineup_reader(self.context))

    def get_live_team_ids(self, obj: Game) -> dict[str, int | None]:
        return live_team_ids(obj)


class GameSerializerForTournament(GameLineupFieldsMixin, serializers.ModelSerializer):
    """Used inside TournamentSerializer which provides _users dict."""

    dire_team = TeamSerializerSlim(many=False, read_only=True)
    radiant_team = TeamSerializerSlim(many=False, read_only=True)
    winning_team = TeamSerializerSlim(many=False, read_only=True)
    herodraft_id = serializers.SerializerMethodField()

    def get_herodraft_id(self, obj: Game) -> int | None:
        if hasattr(obj, "herodraft"):
            return obj.herodraft.id
        return None

    class Meta:
        model = Game

        fields = (
            "pk",
            "radiant_team",
            "dire_team",
            "gameid",
            "round",
            "winning_team",
            "herodraft_id",
            "lineup",
            "live_team_ids",
        )


class GameSerializer(GameLineupFieldsMixin, serializers.ModelSerializer):
    tournament_id = serializers.PrimaryKeyRelatedField(
        source="tournament",
        many=False,
        queryset=Tournament.objects.all(),
        write_only=True,
        required=False,
    )
    dire_team = TeamSerializerForTournament(many=False, read_only=True)
    radiant_team = TeamSerializerForTournament(many=False, read_only=True)
    radiant_team_id = serializers.PrimaryKeyRelatedField(
        source="radiant_team",
        many=False,
        queryset=Team.objects.all(),
        write_only=True,
        required=False,
    )
    dire_team_id = serializers.PrimaryKeyRelatedField(
        source="dire_team",
        many=False,
        queryset=Team.objects.all(),
        write_only=True,
        required=False,
    )

    winning_team = TeamSerializerForTournament(many=False, read_only=True)
    winning_team_id = serializers.PrimaryKeyRelatedField(
        source="winning_team",
        many=False,
        queryset=Team.objects.all(),
        write_only=True,
        required=False,
    )
    herodraft_id = serializers.SerializerMethodField()

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        current_id = getattr(self.instance, "tournament_id", None)
        tournament_id = getattr(attrs.get("tournament"), "pk", current_id)
        moving = self.instance is not None and current_id != tournament_id
        for field in ("radiant_team", "dire_team", "winning_team"):
            if field not in attrs and not moving:
                continue
            team = attrs[field] if field in attrs else getattr(self.instance, field)
            if team is not None and team.tournament_id != tournament_id:
                raise serializers.ValidationError(
                    {f"{field}_id": "The team must belong to this game's tournament."}
                )
        return attrs

    def get_herodraft_id(self, obj: Game) -> int | None:
        if hasattr(obj, "herodraft"):
            return obj.herodraft.id
        return None

    class Meta:
        model = Game

        fields = (
            "pk",
            "tournament_id",
            "radiant_team",
            "radiant_team_id",
            "dire_team",
            "dire_team_id",
            "gameid",
            "round",
            "winning_team",
            "winning_team_id",
            "herodraft_id",
            "lineup",
            "live_team_ids",
        )


class BracketGameSerializer(GameLineupFieldsMixin, serializers.ModelSerializer):
    """Serializer for bracket view with full team details."""

    radiant_team = TeamSerializerForTournament(read_only=True)
    dire_team = TeamSerializerForTournament(read_only=True)
    winning_team = TeamSerializerForTournament(read_only=True)
    herodraft_id = serializers.SerializerMethodField()
    lobby_state = serializers.SerializerMethodField()

    def get_herodraft_id(self, obj: Game) -> int | None:
        if hasattr(obj, "herodraft"):
            return obj.herodraft.id
        return None

    def get_lobby_state(self, obj: Game) -> str | None:
        """State of the game's latest dota_lobby lobby, or None. No password.

        get_bracket prefetches the lobbies into `latest_lobbies`; other
        callers serialize one game and query it.
        """
        lobbies = getattr(obj, "latest_lobbies", None)
        if lobbies is not None:
            return lobbies[0].state if lobbies else None
        return obj.lobbies.values_list("state", flat=True).first()

    class Meta:
        model = Game
        fields = (
            "pk",
            "round",
            "position",
            "bracket_type",
            "elimination_type",
            "radiant_team",
            "dire_team",
            "winning_team",
            "status",
            "next_game",
            "next_game_slot",
            "loser_next_game",
            "loser_next_game_slot",
            "swiss_record_wins",
            "swiss_record_losses",
            "gameid",
            "herodraft_id",
            "lobby_state",
            "lineup",
            "live_team_ids",
        )


class BracketSaveSerializer(serializers.Serializer):
    """Serializer for saving bracket structure."""

    matches = serializers.ListField(
        child=serializers.DictField(), help_text="List of match objects to save"
    )
    version = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Bracket version the payload was built from; a mismatch is a 409",
    )


class BracketGenerateSerializer(serializers.Serializer):
    """Serializer for generating bracket."""

    seeding_method = serializers.ChoiceField(
        choices=["random", "mmr_total", "captain_mmr"], default="mmr_total"
    )


class LeagueMatchSerializer(GameLineupFieldsMixin, serializers.ModelSerializer):
    """Serializer for matches in a league context with captain info."""

    radiant_captain = TournamentUserSerializer(
        source="radiant_team.captain", read_only=True, allow_null=True
    )
    dire_captain = TournamentUserSerializer(
        source="dire_team.captain", read_only=True, allow_null=True
    )
    radiant_team_name = serializers.CharField(
        source="radiant_team.name", read_only=True, allow_null=True
    )
    dire_team_name = serializers.CharField(
        source="dire_team.name", read_only=True, allow_null=True
    )
    tournament_name = serializers.CharField(
        source="tournament.name", read_only=True, allow_null=True
    )
    tournament_pk = serializers.IntegerField(
        source="tournament.pk", read_only=True, allow_null=True
    )
    date_played = serializers.DateTimeField(
        source="tournament.date_played", read_only=True, allow_null=True
    )

    class Meta:
        model = Game
        fields = [
            "pk",
            "tournament_pk",
            "tournament_name",
            "round",
            "date_played",
            "radiant_team",
            "dire_team",
            "radiant_team_name",
            "dire_team_name",
            "radiant_captain",
            "dire_captain",
            "winning_team",
            "gameid",
            "lineup",
            "live_team_ids",
        ]
