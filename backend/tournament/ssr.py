"""Lightweight tournament serializer and view for SSR meta tags."""

from typing import Any

from rest_framework import serializers
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import AllowAny

from org.theme.ssr import org_theme_ssr_fields
from tournament.models import Tournament
from tournament.services.ownership import tournament_organization


class TournamentSerializerSSR(serializers.ModelSerializer):
    league_name = serializers.CharField(source="league.name", default=None)

    class Meta:
        model = Tournament
        fields = ["pk", "name", "league_name"]

    def to_representation(self, instance: Tournament) -> dict[str, Any]:
        org = tournament_organization(instance)
        return {
            **super().to_representation(instance),
            "org_name": org.name if org else None,
            "org_logo": (org.logo or None) if org else None,
            **org_theme_ssr_fields(org),
        }


class TournamentSSRView(RetrieveAPIView):
    serializer_class = TournamentSerializerSSR
    permission_classes = [AllowAny]
    queryset = Tournament.objects.select_related("league__organization")
