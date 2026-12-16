"""Validation for the members-only signup settings on events, series and
org defaults."""

import re
from typing import Any

from rest_framework import serializers

from events.constants import MembershipRequirement

MAX_MEMBERSHIP_ROLES = 25
_SNOWFLAKE = re.compile(r"[0-9]{17,20}")
_DISCORD_MODES = (
    MembershipRequirement.DISCORD_GUILD,
    MembershipRequirement.DISCORD_ROLE,
)


def _role_ids(value: object) -> list[str]:
    if not isinstance(value, list):
        raise serializers.ValidationError(
            {"membership_discord_role_ids": "Must be a list of Discord role IDs."}
        )
    roles = [str(v) for v in value]
    if len(roles) > MAX_MEMBERSHIP_ROLES:
        raise serializers.ValidationError(
            {
                "membership_discord_role_ids": (
                    f"Pick at most {MAX_MEMBERSHIP_ROLES} roles."
                )
            }
        )
    if any(not _SNOWFLAKE.fullmatch(r) for r in roles):
        raise serializers.ValidationError(
            {"membership_discord_role_ids": "Must be valid Discord role IDs."}
        )
    return list(dict.fromkeys(roles))


def validate_membership_settings(data: dict[str, Any], source: object | None) -> None:
    """Normalise ``data`` in place; ``source`` supplies values not being changed."""
    if "membership_discord_role_ids" in data:
        data["membership_discord_role_ids"] = _role_ids(
            data["membership_discord_role_ids"]
        )
    mode = data.get(
        "membership_requirement",
        getattr(source, "membership_requirement", MembershipRequirement.NONE),
    )
    roles = data.get(
        "membership_discord_role_ids",
        getattr(source, "membership_discord_role_ids", None) or [],
    )
    if mode == MembershipRequirement.DISCORD_ROLE and not roles:
        raise serializers.ValidationError(
            {"membership_discord_role_ids": "Pick at least one Discord role."}
        )
    org = data.get("organization") or getattr(source, "organization", None)
    if (
        "membership_requirement" in data
        and mode in _DISCORD_MODES
        and org is not None
        and not _SNOWFLAKE.fullmatch(str(org.discord_server_id or ""))
    ):
        raise serializers.ValidationError(
            {
                "membership_requirement": (
                    "Set the organization's Discord server before requiring "
                    "Discord membership."
                )
            }
        )
