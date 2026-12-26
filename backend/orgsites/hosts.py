from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from django.conf import settings
from django.db.models import Exists, OuterRef, Subquery

from org.feature_keys import FeatureKey
from org.models import Organization, OrgFeature
from orgsites.models import OrgSiteLabel
from orgsites.site_urls import canonical_hosts, canonical_url, site_root_url


class SiteKind(StrEnum):
    CANONICAL = "canonical"
    ORG = "org"
    DEAD = "dead"


@dataclass(frozen=True)
class Site:
    kind: SiteKind
    organization_id: int | None = None  # also set on DEAD when the org is known
    label: str | None = None
    replacement: str | None = None  # DEAD only: the org's live label


CANONICAL_SITE: Final = Site(SiteKind.CANONICAL)


def normalize_host(raw: str) -> str:
    host = raw.strip().lower()
    if host.startswith("["):
        return host.partition("]")[0] + "]"
    return host.partition(":")[0].removesuffix(".")


def is_under_base(hostname: str) -> bool:
    base = settings.ORG_SITE_BASE_DOMAIN
    return bool(base) and hostname.endswith(f".{base}")


def resolve_site(hostname: str) -> Site:
    """The site a normalized hostname names. Anything unknown under the base is DEAD."""
    if not is_under_base(hostname) or hostname in canonical_hosts():
        return CANONICAL_SITE
    label = hostname.removesuffix(f".{settings.ORG_SITE_BASE_DOMAIN}")
    if not label or "." in label:
        return Site(SiteKind.DEAD)

    row = (
        OrgSiteLabel.objects.filter(label=label)
        .annotate(
            org_exists=Exists(
                Organization.objects.filter(pk=OuterRef("organization_id"))
            ),
            unlocked=Exists(
                OrgFeature.objects.filter(
                    organization_id=OuterRef("organization_id"),
                    feature=FeatureKey.SUBDOMAIN.value,
                    enabled=True,
                )
            ),
            live_label=Subquery(
                OrgSiteLabel.objects.filter(
                    organization_id=OuterRef("organization_id"),
                    released_at__isnull=True,
                ).values("label")[:1]
            ),
        )
        .first()
    )
    if row is None or not row.org_exists:
        return Site(SiteKind.DEAD, label=label)
    if row.unlocked and row.released_at is None:
        return Site(SiteKind.ORG, row.organization_id, label)
    return Site(
        SiteKind.DEAD,
        row.organization_id,
        label,
        row.live_label if row.unlocked else None,
    )


def site_canonical_url(site: Site) -> str:
    if site.organization_id is None:
        return canonical_url()
    return canonical_url(f"/organizations/{site.organization_id}")


def site_replacement_url(site: Site) -> str | None:
    return site_root_url(site.replacement) if site.replacement else None
