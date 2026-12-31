from typing import Any

from django.conf import settings
from django.shortcuts import get_object_or_404
from pydantic import ValidationError
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from common.site_scope import site_organization_id
from org.feature_errors import require_org_admin
from org.feature_keys import FeatureKey
from org.models import Organization
from org.permissions import can_view_org_members
from orgsites.api_schemas import (
    HeldLabel,
    SiteContext,
    SiteOrganization,
    SiteViewer,
    SubdomainSettings,
    SubdomainWrite,
)
from orgsites.hosts import site_canonical_url, site_replacement_url
from orgsites.labels import LabelError
from orgsites.services import active_label, held_labels, release_label, set_label
from orgsites.site_urls import site_root_url


def _settings_payload(org: Organization) -> dict[str, Any]:
    base = settings.ORG_SITE_BASE_DOMAIN
    label = active_label(org.pk)
    return SubdomainSettings(
        enabled=bool(base),
        base_domain=base,
        label=label,
        url=site_root_url(label) if base and label else None,
        held=[
            HeldLabel(label=name, until=until) for name, until in held_labels(org.pk)
        ],
    ).model_dump(mode="json")


def _refused(
    code: str, detail: str, status_code: int = status.HTTP_400_BAD_REQUEST
) -> Response:
    return Response({"code": code, "detail": detail}, status=status_code)


@api_view(["GET", "PUT", "DELETE"])
@parser_classes([JSONParser])
@permission_classes([AllowAny])
def org_subdomain(request: Request, org_id: int) -> Response:
    org = get_object_or_404(Organization, pk=org_id)
    require_org_admin(request.user, org, FeatureKey.SUBDOMAIN)

    if request.method != "GET" and not settings.ORG_SITE_BASE_DOMAIN:
        return _refused(
            "org_sites_disabled",
            "Organization addresses are not available on this server.",
            status.HTTP_409_CONFLICT,
        )

    if request.method == "PUT":
        try:
            body = SubdomainWrite.model_validate(request.data)
        except ValidationError:
            return _refused("invalid_request", "Send only a label, as text.")
        try:
            set_label(org, body.label, actor=request.user)
        except LabelError as exc:
            return _refused(exc.code, exc.detail)
    elif request.method == "DELETE":
        release_label(org, actor=request.user)

    return Response(_settings_payload(org))


def site_context(request: Request) -> dict[str, Any]:
    current = request.org_site
    org_id = site_organization_id(request)
    org = None
    if org_id is not None:
        org = Organization.objects.nocache().get(pk=org_id)
    return SiteContext(
        kind=current.kind.value,
        label=current.label,
        organization=org
        and SiteOrganization(
            pk=org.pk,
            name=org.name,
            logo=org.logo,
            description=org.description,
            members_private=org.members_private,
        ),
        canonical_url=site_canonical_url(current),
        replacement_url=site_replacement_url(current),
        viewer=SiteViewer(
            can_view_members=org is not None and can_view_org_members(request.user, org)
        ),
    ).model_dump(mode="json")


@api_view(["GET"])
@permission_classes([AllowAny])
def site(request: Request) -> Response:
    response = Response(site_context(request))
    response["Cache-Control"] = "private, no-store"
    return response
