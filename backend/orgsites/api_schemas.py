from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class HeldLabel(BaseModel):
    label: str
    until: datetime


class SubdomainSettings(BaseModel):
    enabled: bool
    base_domain: str
    label: str | None
    url: str | None
    held: list[HeldLabel]


class SubdomainWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str


class SiteOrganization(BaseModel):
    pk: int
    name: str
    logo: str
    description: str
    members_private: bool


class SiteViewer(BaseModel):
    can_view_members: bool


class SiteContext(BaseModel):
    kind: Literal["canonical", "org", "dead"]
    label: str | None
    organization: SiteOrganization | None
    canonical_url: str
    replacement_url: str | None
    viewer: SiteViewer


class OrgSiteApi(BaseModel):
    """Export root: its nested models become the frontend's schemas."""

    subdomain: SubdomainSettings
    site: SiteContext
