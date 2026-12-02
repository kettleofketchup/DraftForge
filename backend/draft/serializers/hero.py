from typing import Any

from rest_framework import serializers

from app.models import CustomUser
from draft.catalogs.schemas import ConfigurationReadError
from draft.catalogs.validation import ConfigurationError, validate_snapshot
from draft.models import DraftTeam, HeroDraft, HeroDraftEvent, HeroDraftRound
from draft.services.configuration.registry import RegistrySubject, registry_for_subject
from org.models import OrgUser
from telemetry.logging import get_logger
from tournament.models import TeamState
from tournament.serializers.game_lineup import lineup_reader, lineup_summary
from tournament.serializers.users import tournament_organization
from user.querysets import with_user_profiles
from user.serializers import TournamentUserSerializer

log = get_logger(__name__)

UNREADABLE_CONFIGURATION = (
    "Draft configuration could not be read. Reconnect to request the latest state."
)


class HeroDraftRoundSerializerFull(serializers.ModelSerializer):
    """Full serializer for HeroDraftRound with all fields."""

    team_name = serializers.SerializerMethodField()

    class Meta:
        model = HeroDraftRound
        fields = [
            "id",
            "round_number",
            "action_type",
            "hero_id",
            "state",
            "grace_time_ms",
            "started_at",
            "completed_at",
            "draft_team",
            "team_name",
        ]

    def get_team_name(self, obj: HeroDraftRound) -> str | None:
        """Get the team name from the draft team's tournament team."""
        if obj.draft_team and obj.draft_team.tournament_team:
            return obj.draft_team.tournament_team.name
        return None


class DraftTeamSerializerFull(serializers.ModelSerializer):
    """Full serializer for DraftTeam with captain and team members."""

    captain = TournamentUserSerializer(read_only=True)
    team_name = serializers.CharField(source="tournament_team.name", read_only=True)
    members = TournamentUserSerializer(
        source="tournament_team.members", many=True, read_only=True
    )

    class Meta:
        model = DraftTeam
        fields = [
            "id",
            "tournament_team",
            "captain",
            "team_name",
            "members",
            "is_first_pick",
            "is_radiant",
            "reserve_time_remaining",
            "is_ready",
            "is_connected",
        ]


HERODRAFT_GUILD_NICKNAMES = "herodraft_guild_nicknames"
HERODRAFT_PINNED = "herodraft_pinned"

PinnedSides = dict[int, tuple[TeamState, list[CustomUser]]]


def _pinned_ids(state: TeamState) -> list[int]:
    """Pinned members, by the live ``members`` rule: the captain only when a member."""
    return sorted(state.payload["member_ids"])


def pinned_sides(draft: HeroDraft, context: dict[str, Any]) -> PinnedSides:
    """Each team's readable pinned lineup state and its surviving people.

    Pending games without a lineup lock stay live (empty result).
    """
    game = draft.game
    if game is None or game.active_lineup_id is None:
        return {}
    can_read = lineup_reader(context)
    revision = game.active_lineup
    if not can_read(revision.scope):
        return {}
    states = [
        state
        for state in (revision.radiant_state, revision.dire_state)
        if can_read(state.scope)
    ]
    ids = {pk for state in states for pk in _pinned_ids(state)}
    users = {
        user.pk: user
        for user in with_user_profiles(CustomUser.objects.filter(pk__in=ids), dota=True)
    }
    return {
        state.team_identity_id: (
            state,
            [users[pk] for pk in _pinned_ids(state) if pk in users],
        )
        for state in states
    }


class HeroDraftUserSerializer(TournamentUserSerializer):
    """Captain/member with the draft tournament org's server nickname."""

    guildNickname = serializers.SerializerMethodField()

    class Meta(TournamentUserSerializer.Meta):
        fields = (*TournamentUserSerializer.Meta.fields, "guildNickname")

    def get_guildNickname(self, user: CustomUser) -> str | None:
        return self.context.get(HERODRAFT_GUILD_NICKNAMES, {}).get(user.pk)


class HeroDraftTeamSerializer(DraftTeamSerializerFull):
    """A draft side. ``captain`` and ``members`` stay live for turn and
    permission checks; when the game's lineup is pinned, ``team_name`` and
    ``pinned_members`` show the pinned lineup."""

    captain = HeroDraftUserSerializer(read_only=True)
    members = HeroDraftUserSerializer(
        source="tournament_team.members", many=True, read_only=True
    )

    class Meta(DraftTeamSerializerFull.Meta):
        pass

    def to_representation(self, instance: DraftTeam) -> dict[str, Any]:
        data = super().to_representation(instance)
        pinned = self.context.get(HERODRAFT_PINNED, {}).get(instance.tournament_team_id)
        data["team_state_id"] = None
        data["pinned_captain_id"] = None
        data["pinned_member_ids"] = None
        data["pinned_members"] = None
        if pinned is not None:
            state, users = pinned
            data["team_state_id"] = str(state.pk)
            data["team_name"] = state.payload["name"]
            data["pinned_captain_id"] = state.payload["captain_id"]
            data["pinned_member_ids"] = _pinned_ids(state)
            data["pinned_members"] = HeroDraftUserSerializer(
                users, many=True, context=self.context
            ).data
        return data


class HeroDraftEventSerializer(serializers.ModelSerializer):
    """Serializer for HeroDraft events with full captain info for toasts."""

    draft_team = DraftTeamSerializerFull(read_only=True)

    class Meta:
        model = HeroDraftEvent
        fields = ["id", "event_type", "draft_team", "metadata", "created_at"]


class HeroDraftSerializer(serializers.ModelSerializer):
    """Full serializer for HeroDraft with nested relations."""

    _snapshot: dict[str, Any] | None
    _configuration_error: dict[str, Any] | None
    draft_config = serializers.SerializerMethodField()
    configuration_error = serializers.SerializerMethodField()
    configuration_revision = serializers.IntegerField(read_only=True)
    pk = serializers.IntegerField(source="id", read_only=True)
    draft_teams = HeroDraftTeamSerializer(many=True, read_only=True)
    rounds = HeroDraftRoundSerializerFull(many=True, read_only=True)
    roll_winner = serializers.SerializerMethodField()
    current_round = serializers.SerializerMethodField()
    tournament_id = serializers.SerializerMethodField()
    organization_pk = serializers.SerializerMethodField()
    league_pk = serializers.SerializerMethodField()
    lineup = serializers.SerializerMethodField()

    class Meta:
        model = HeroDraft
        fields = [
            "pk",
            "id",
            "game",
            "tournament_id",
            "organization_pk",
            "league_pk",
            "draft_config",
            "configuration_revision",
            "configuration_error",
            "state",
            "roll_winner",
            "draft_teams",
            "rounds",
            "current_round",
            "is_manual_pause",
            "timer_enabled",
            "created_at",
            "updated_at",
            "lineup",
        ]

    def get_lineup(self, obj: HeroDraft) -> dict[str, Any] | None:
        if obj.game is None:
            return None
        return lineup_summary(obj.game, lineup_reader(self.context))

    def get_current_round(self, obj: HeroDraft) -> int | None:
        active_round = obj.rounds.filter(state="active").first()
        if active_round:
            # Return index (0-based) into rounds array for frontend compatibility
            return active_round.round_number - 1
        return None

    def get_tournament_id(self, obj: HeroDraft) -> int | None:
        if obj.game and obj.game.tournament:
            return obj.game.tournament.id
        return None

    def get_draft_config(self, obj: HeroDraft) -> dict[str, Any] | None:
        return self._snapshot

    def get_configuration_error(self, obj: HeroDraft) -> dict[str, Any] | None:
        return self._configuration_error

    def to_representation(self, instance: HeroDraft) -> dict[str, Any]:
        self._snapshot = None
        self._configuration_error = None
        try:
            self._snapshot = validate_snapshot(
                instance.draft_config,
                registry=registry_for_subject(
                    RegistrySubject(kind="draft", pk=instance.pk)
                ),
            ).model_dump(mode="json")
        except ConfigurationError as exc:
            self._configuration_error = ConfigurationReadError(
                code=exc.code,
                detail=UNREADABLE_CONFIGURATION,
            ).model_dump(mode="json")
            log.error(
                "draft_configuration_unreadable",
                system="herodraft",
                subsystem="configuration",
                draft_id=instance.pk,
                configuration_revision=instance.configuration_revision,
                code=exc.code,
            )
        org = tournament_organization(
            instance.game.tournament if instance.game else None
        )
        pinned = pinned_sides(instance, self.context)
        self.context[HERODRAFT_PINNED] = pinned
        nicknames: dict[int, str | None] = {}
        if org is not None:
            user_ids: set[int] = {
                user.pk for _state, users in pinned.values() for user in users
            }
            for draft_team in instance.draft_teams.all():
                team = draft_team.tournament_team
                if team.captain_id:
                    user_ids.add(team.captain_id)
                user_ids.update(member.pk for member in team.members.all())
            nicknames = dict(
                OrgUser.objects.nocache()
                .filter(organization=org, user_id__in=user_ids)
                .values_list("user_id", "guild_nickname")
            )
        self._organization_pk = org.pk if org else None
        self.context[HERODRAFT_GUILD_NICKNAMES] = nicknames
        return super().to_representation(instance)

    def get_organization_pk(self, obj: HeroDraft) -> int | None:
        return self._organization_pk

    def get_league_pk(self, obj: HeroDraft) -> int | None:
        if obj.game and obj.game.tournament:
            return obj.game.tournament.league_id
        return None

    def get_roll_winner(self, obj: HeroDraft) -> dict[str, Any] | None:
        if obj.roll_winner_id is None:
            return None
        winner = next(
            (t for t in obj.draft_teams.all() if t.pk == obj.roll_winner_id),
            obj.roll_winner,
        )
        return HeroDraftTeamSerializer(winner, context=self.context).data
