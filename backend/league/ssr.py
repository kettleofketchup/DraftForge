"""Lightweight league serializer and view for SSR meta tags."""

from typing import Any

from rest_framework import serializers
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import AllowAny

from league.models import League
from org.theme.ssr import org_theme_ssr_fields


class LeagueSerializerSSR(serializers.ModelSerializer):
    org_name = serializers.CharField(source="organization.name", default=None)
    org_logo = serializers.SerializerMethodField()

    class Meta:
        model = League
        fields = ["pk", "name", "description", "org_name", "org_logo"]

    def get_org_logo(self, obj: League) -> str | None:
        if obj.organization and obj.organization.logo:
            return obj.organization.logo
        return None

    def to_representation(self, instance: League) -> dict[str, Any]:
        return {
            **super().to_representation(instance),
            **org_theme_ssr_fields(instance.organization),
        }


class LeagueSSRView(RetrieveAPIView):
    serializer_class = LeagueSerializerSSR
    permission_classes = [AllowAny]
    queryset = League.objects.select_related("organization")
