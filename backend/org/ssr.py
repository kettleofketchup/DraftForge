"""Lightweight organization serializer and view for SSR meta tags."""

from typing import Any

from rest_framework import serializers
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import AllowAny

from org.models import Organization
from org.theme.ssr import org_theme_ssr_fields


class OrganizationSerializerSSR(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["pk", "name", "description", "logo"]

    def to_representation(self, instance: Organization) -> dict[str, Any]:
        return {
            **super().to_representation(instance),
            **org_theme_ssr_fields(instance),
        }


class OrganizationSSRView(RetrieveAPIView):
    serializer_class = OrganizationSerializerSSR
    permission_classes = [AllowAny]
    queryset = Organization.objects.all()
