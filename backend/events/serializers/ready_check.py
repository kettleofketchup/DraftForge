from rest_framework import serializers

from app.models import CustomUser
from events.models import ReadyCheck, ReadyCheckEntry
from events.ready_check_constants import ReadyCheckEntryState


class EventStaffUserSerializer(serializers.ModelSerializer):
    avatarUrl = serializers.CharField(read_only=True)
    guildNickname = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "pk",
            "username",
            "nickname",
            "discordNickname",
            "guildNickname",
            "avatarUrl",
        ]
        read_only_fields = fields

    def get_guildNickname(self, obj: CustomUser) -> str | None:
        nicks: dict[int, str | None] = self.context.get("_staff_guild_nicknames", {})
        return nicks.get(obj.pk)


class ReadyCheckEntrySerializer(serializers.ModelSerializer):
    signup_id = serializers.IntegerField(read_only=True, allow_null=True)
    user = EventStaffUserSerializer(read_only=True)

    class Meta:
        model = ReadyCheckEntry
        fields = [
            "id",
            "signup_id",
            "user",
            "state",
            "confirmed_via",
            "confirmed_at",
            "nudged_at",
            "dropped_at",
        ]
        read_only_fields = fields


class ReadyCheckSerializer(serializers.ModelSerializer):
    mode = serializers.SerializerMethodField()
    min_completion_pct = serializers.SerializerMethodField()
    low_completion_action = serializers.SerializerMethodField()
    counts = serializers.SerializerMethodField()
    opened_by = EventStaffUserSerializer(read_only=True, allow_null=True)
    resolved_by = EventStaffUserSerializer(read_only=True, allow_null=True)
    entries = ReadyCheckEntrySerializer(many=True, read_only=True)

    class Meta:
        model = ReadyCheck
        fields = [
            "id",
            "phase",
            "outcome",
            "mode",
            "completion_pct",
            "min_completion_pct",
            "low_completion_action",
            "counts",
            "opened_at",
            "escalated_at",
            "chased_at",
            "closed_at",
            "cancelled_at",
            "last_progress_at",
            "opened_by",
            "resolved_by",
            "resolve_reason",
            "entries",
        ]
        read_only_fields = fields

    def get_mode(self, obj: ReadyCheck) -> str:
        return obj.settings_snapshot["effective_mode"]

    def get_min_completion_pct(self, obj: ReadyCheck) -> int:
        return int(obj.settings_snapshot["ready_check_min_completion_pct"])

    def get_low_completion_action(self, obj: ReadyCheck) -> str:
        return obj.settings_snapshot["ready_check_low_completion_action"]

    def get_counts(self, obj: ReadyCheck) -> dict[str, int]:
        entries = list(obj.entries.all())
        counts = {"asked": len(entries)}
        for state in ReadyCheckEntryState:
            counts[state.value] = sum(1 for e in entries if e.state == state)
        return counts


class ReadyCheckResolveInputSerializer(serializers.Serializer):
    apply_drops = serializers.BooleanField()
    keep_signup_ids = serializers.ListField(
        child=serializers.IntegerField(), allow_empty=True, required=False, default=list
    )
    reason = serializers.CharField(
        max_length=500, allow_blank=False, trim_whitespace=True
    )


class VoicePresenceOverrideInputSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    present = serializers.BooleanField()
    reason = serializers.CharField(
        max_length=500, allow_blank=False, trim_whitespace=True
    )


class ReadyCheckConfirmInputSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
