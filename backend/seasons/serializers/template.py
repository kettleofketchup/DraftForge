from rest_framework import serializers

from seasons.api_schemas import SeasonConfigIn
from seasons.models import SeasonTemplate


class SeasonTemplateSerializer(serializers.ModelSerializer):
    league_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = SeasonTemplate
        fields = (
            "pk",
            "league_id",
            "name",
            "description",
            "is_default",
            *SeasonConfigIn.model_fields,
            "created_at",
            "updated_at",
        )
        read_only_fields = fields
