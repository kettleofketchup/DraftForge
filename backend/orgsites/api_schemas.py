from datetime import datetime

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


class OrgSiteApi(BaseModel):
    """Export root: its nested models become the frontend's schemas."""

    subdomain: SubdomainSettings
