from typing import Any

from rest_framework import serializers

from seasons.api_schemas import SeasonConfigIn
from seasons.models import SeasonTemplate
from seasons.notices.config import resolve_config


class SeasonTemplateSerializer(serializers.ModelSerializer):
    league_id = serializers.IntegerField(read_only=True)
    notifications = serializers.SerializerMethodField()

    class Meta:
        model = SeasonTemplate
        fields = (
            "pk",
            "league_id",
            "name",
            "description",
            "is_default",
            *SeasonConfigIn.model_fields,
            "notifications",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_notifications(self, obj: SeasonTemplate) -> dict[str, Any]:
        return resolve_config(obj.notifications).model_dump(mode="json")
