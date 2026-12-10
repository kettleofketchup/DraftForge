from __future__ import annotations

import datetime
from typing import Any

from django.utils import timezone
from rest_framework import serializers

from org.models_restrictions import (
    RESTRICTION_REASON_MAX_LENGTH,
    MemberRsvpRestriction,
)
from user.cache import serialize_users_core


class AddRestrictionSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=RESTRICTION_REASON_MAX_LENGTH, trim_whitespace=True
    )
    expires_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate_expires_at(
        self, value: datetime.datetime | None
    ) -> datetime.datetime | None:
        if value is not None and value <= timezone.now():
            raise serializers.ValidationError("Pick a time in the future.")
        return value


def _iso(value: datetime.datetime | None) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value else None


def restriction_rows(
    rows: list[MemberRsvpRestriction], now: datetime.datetime
) -> list[dict[str, Any]]:
    """Full rows for staff, with the people who added and lifted each one."""
    people = serialize_users_core(
        {pk for r in rows for pk in (r.created_by_id, r.lifted_by_id) if pk}
    )
    return [
        {
            "id": r.pk,
            "user_id": r.org_user.user_id,
            "reason": r.reason,
            "created_at": _iso(r.created_at),
            "created_by": people.get(r.created_by_id) if r.created_by_id else None,
            "expires_at": _iso(r.expires_at),
            "lifted_at": _iso(r.lifted_at),
            "lifted_by": people.get(r.lifted_by_id) if r.lifted_by_id else None,
            "active": r.is_active(now),
        }
        for r in rows
    ]


def active_summary(row: MemberRsvpRestriction) -> dict[str, Any]:
    return {
        "id": row.pk,
        "user_id": row.org_user.user_id,
        "expires_at": _iso(row.expires_at),
        "created_at": _iso(row.created_at),
    }
