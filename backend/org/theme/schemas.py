"""Organization theme payloads. No Django imports: the Zod exporter runs under `python -I`."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

ThemeId = Literal["neon", "slate", "aegis", "tidal"]
Radius = Literal["square", "small", "medium", "large", "round"]
HeadingFont = Literal["system", "inter", "sofia-sans-extra-condensed", "nunito"]
HexColor = Annotated[
    str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$", to_lower=True)
]

# Field -> removed value -> replacement (None drops the override; `base` needs a value).
RETIRED_VALUES: dict[str, dict[str, str | None]] = {}


class OrgThemeFields(BaseModel):
    base: ThemeId
    primary: HexColor | None = None
    accent: HexColor | None = None
    background_tint: HexColor | None = None
    radius: Radius | None = None
    heading_font: HeadingFont | None = None


class OrgThemeUpdate(OrgThemeFields):
    model_config = ConfigDict(extra="forbid")


class OrgThemeConfig(OrgThemeFields):
    model_config = ConfigDict(
        extra="ignore", json_schema_serialization_defaults_required=True
    )


class OrgThemeResponse(BaseModel):
    organization_pk: int
    theme: OrgThemeConfig | None


# Export root: zod_bundle emits only what one model references.
class OrgThemeApi(BaseModel):
    update: OrgThemeUpdate
    response: OrgThemeResponse


def parse_stored_theme(stored: object) -> OrgThemeConfig:
    """Raises pydantic.ValidationError when the stored JSON is not a theme."""
    if isinstance(stored, dict):
        stored = {
            field: RETIRED_VALUES.get(field, {}).get(value, value)
            if isinstance(value, str)
            else value
            for field, value in stored.items()
        }
    return OrgThemeConfig.model_validate(stored)
