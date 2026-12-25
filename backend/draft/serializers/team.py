"""Team draft REST serializers."""

from typing import Final

from rest_framework import serializers

from app.models import CustomUser
from draft.models import Draft, DraftEvent, DraftRound
from draft.round_writes import DraftActionRequired
from tournament.models import Tournament
from tournament.serializers.draft import (
    DraftRoundSerializerSlim,
    draft_history_metadata,
    round_availability,
    round_checkpoint_id,
)
from tournament.serializers.team import TeamSerializerForTournament, TeamSerializerSlim
from tournament.serializers.users import serialize_user_with_mmr
from user.serializers import TournamentUserSerializer, UserPkField


class DraftPredictMMRSerializer(serializers.Serializer):
    pk = serializers.IntegerField(required=True)


class TournamentSerializerDraft(serializers.ModelSerializer):
    teams = TeamSerializerSlim(many=True, read_only=True)
    users = serializers.SerializerMethodField()

    tournament_type = serializers.CharField(read_only=False)
    captains = UserPkField(many=True, read_only=True)

    def get_users(self, tournament: Tournament) -> list[int]:
        """Return user PKs only — full data provided via _users dict."""
        return [u.pk for u in tournament.users.all()]

    class Meta:
        model = Tournament
        fields = (
            "pk",
            "name",
            "date_played",
            "users",
            "teams",
            "captains",
            "tournament_type",
        )


class DraftSerializer(serializers.ModelSerializer):
    tournament = TournamentSerializerDraft(
        many=False,
        read_only=True,
    )
    users_remaining = serializers.SerializerMethodField()
    history = serializers.SerializerMethodField()

    draft_rounds = DraftRoundSerializerSlim(
        many=True,
        read_only=True,
    )

    def get_users_remaining(self, draft: Draft) -> list[int]:
        """Return user PKs only — full data provided via _users dict."""
        return [u.pk for u in draft.users_remaining]

    def get_history(self, draft: Draft) -> dict[str, str | int | None]:
        return draft_history_metadata(draft)

    class Meta:
        model = Draft
        fields = (
            "pk",
            "tournament",
            "draft_rounds",
            "draft_style",
            "users_remaining",
            "latest_round",
            "history",
        )


class DraftSerializerMMRs(serializers.ModelSerializer):
    class Meta:
        model = Draft
        fields = (
            "pk",
            "snake_first_pick_mmr",
            "snake_last_pick_mmr",
            "normal_first_pick_mmr",
            "normal_last_pick_mmr",
        )


class DraftRoundSerializer(serializers.ModelSerializer):
    draft = serializers.PrimaryKeyRelatedField(
        many=False,
        queryset=Draft.objects.all(),
        write_only=True,
        required=False,
    )
    captain = serializers.SerializerMethodField()
    captain_id = serializers.PrimaryKeyRelatedField(
        source="captain",
        many=False,
        queryset=CustomUser.objects.all(),
        write_only=True,
        required=False,
    )
    pick_phase = serializers.IntegerField()
    pick_number = serializers.IntegerField()
    team = TeamSerializerForTournament(many=False, read_only=True)

    choice = serializers.SerializerMethodField()
    choice_id = serializers.PrimaryKeyRelatedField(
        source="choice",
        many=False,
        queryset=CustomUser.objects.all(),
        write_only=True,
        required=False,
    )
    committed_checkpoint_id = serializers.SerializerMethodField()
    history_availability = serializers.SerializerMethodField()

    def get_committed_checkpoint_id(self, draft_round: DraftRound) -> str | None:
        return round_checkpoint_id(draft_round)

    def get_history_availability(self, draft_round: DraftRound) -> str:
        return round_availability(draft_round)

    def get_captain(self, draft_round: DraftRound) -> dict | None:
        return serialize_user_with_mmr(
            draft_round.captain, draft_round.draft.tournament
        )

    def get_choice(self, draft_round: DraftRound) -> dict | None:
        return serialize_user_with_mmr(draft_round.choice, draft_round.draft.tournament)

    def validate(self, attrs: dict) -> dict:
        assigned = {"captain", "choice"} & set(attrs)
        if self.instance is not None:
            assigned |= {
                key
                for key in ("draft", "pick_number", "pick_phase")
                if key in attrs and attrs[key] != getattr(self.instance, key)
            }
        if assigned:
            raise serializers.ValidationError(
                {
                    "code": DraftActionRequired.code,
                    "detail": "Use the draft pick, undo and setup actions instead.",
                    "fields": sorted(assigned),
                }
            )
        return attrs

    class Meta:
        model = DraftRound
        fields = (
            "pk",
            "draft",
            "captain",
            "captain_id",
            "pick_phase",
            "pick_number",
            "choice",
            "choice_id",
            "team",
            "committed_checkpoint_id",
            "history_availability",
        )


class DraftEventSerializer(serializers.ModelSerializer):
    actor = TournamentUserSerializer(read_only=True)

    class Meta:
        model = DraftEvent
        fields = (
            "pk",
            "event_type",
            "payload",
            "actor",
            "created_at",
        )


PUBLIC_EVENT_ACTOR_FIELDS: Final[tuple[str, ...]] = (
    "pk",
    "username",
    "nickname",
    "discordNickname",
    "avatar",
    "avatarUrl",
)
PRIVATE_EVENT_USER_FIELDS: Final[frozenset[str]] = frozenset(
    TournamentUserSerializer.Meta.fields
) - frozenset(PUBLIC_EVENT_ACTOR_FIELDS)


class PublicEventActorSerializer(serializers.ModelSerializer):
    nickname = serializers.CharField(allow_null=True, allow_blank=True, read_only=True)
    avatar = serializers.CharField(allow_null=True, allow_blank=True, read_only=True)

    class Meta:
        model = CustomUser
        fields = PUBLIC_EVENT_ACTOR_FIELDS
        read_only_fields = PUBLIC_EVENT_ACTOR_FIELDS


class PublicDraftEventSerializer(DraftEventSerializer):
    actor = PublicEventActorSerializer(read_only=True)
