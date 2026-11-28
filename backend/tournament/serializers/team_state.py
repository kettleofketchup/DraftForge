from collections.abc import Sequence
from typing import Any

from rest_framework.request import Request

from app.models import CustomUser
from tournament.models import TeamState

PERSON_KEYS: tuple[str, ...] = ("captain_id", "deputy_captain_id")
ROSTER_KEYS: tuple[str, ...] = ("member_ids", "dropin_ids", "left_ids")


def state_person_ids(states: Sequence[TeamState]) -> set[int]:
    ids: set[int] = set()
    for state in states:
        payload = state.payload
        ids.update(payload[key] for key in PERSON_KEYS if payload[key] is not None)
        for key in ROSTER_KEYS:
            ids.update(payload[key])
    return ids


def hydrate_people(user_ids: set[int]) -> dict[str, dict[str, Any]]:
    people: dict[str, dict[str, Any]] = {
        str(pk): {"pk": pk, "available": False} for pk in sorted(user_ids)
    }
    if not user_ids:
        return people
    users = (
        CustomUser.objects.nocache()
        .filter(pk__in=user_ids)
        .select_related("base_profile")
        .only(
            "pk",
            "username",
            "discordId",
            "discordNickname",
            "base_profile__nickname",
            "base_profile__avatar",
        )
    )
    for user in users:
        people[str(user.pk)] = {
            "pk": user.pk,
            "available": True,
            "username": user.username,
            "nickname": user.nickname,
            "avatar": user.avatar,
            "discordId": user.discordId,
            "discordNickname": user.discordNickname,
            "avatarUrl": user.avatarUrl,
        }
    return people


def state_envelope(state: TeamState) -> dict[str, Any]:
    return {
        "id": str(state.pk),
        "team_identity_id": state.team_identity_id,
        "revision": state.revision,
        "schema_version": state.schema_version,
        "recorded_at": state.recorded_at.isoformat().replace("+00:00", "Z"),
        "origin": state.origin,
        "view_mode": "pinned",
        "payload": state.payload,
    }


def serialize_team_states(
    states: Sequence[TeamState], *, request: Request
) -> dict[str, Any]:
    return {
        "states": {str(state.pk): state_envelope(state) for state in states},
        "people": hydrate_people(state_person_ids(states)),
    }
