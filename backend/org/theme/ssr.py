from typing import Any, TypedDict

from org.models import Organization
from org.theme.service import get_org_theme


class OrgThemeSSRFields(TypedDict):
    org_pk: int | None
    org_theme: dict[str, Any] | None


def org_theme_ssr_fields(org: Organization | None) -> OrgThemeSSRFields:
    """Both keys are always present: the frontend reads a missing key as "unknown"."""
    if org is None:
        return {"org_pk": None, "org_theme": None}
    theme = get_org_theme(org.pk)
    return {
        "org_pk": org.pk,
        "org_theme": theme.model_dump(mode="json") if theme else None,
    }
