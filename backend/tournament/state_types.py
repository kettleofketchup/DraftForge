from dataclasses import dataclass
from typing import TypedDict

from django.core.exceptions import ValidationError


@dataclass(frozen=True)
class RecordedScope:
    organization_id: int | None = None
    league_id: int | None = None
    tournament_id: int | None = None


class RatingContext(TypedDict):
    organization_id: int | None
    league_id: int | None
    game_type: int


class TeamStatePayload(TypedDict):
    name: str
    captain_id: int | None
    deputy_captain_id: int | None
    member_ids: list[int]
    dropin_ids: list[int]
    left_ids: list[int]
    league_user_ids: list[int]
    draft_order: int | None
    points: int
    placement: int | None
    rating_context: RatingContext
    draft_mmr_by_user_id: dict[str, int]
    total_draft_mmr: int


def validate_team_payload(payload: object) -> None:
    def integer(value: object, *, nullable: bool = False) -> bool:
        return (nullable and value is None) or type(value) is int

    if not isinstance(payload, dict) or set(payload) != set(
        TeamStatePayload.__annotations__
    ):
        raise ValidationError("Invalid team state payload fields.")
    if not isinstance(payload["name"], str):
        raise ValidationError("Team name must be text.")
    for key in ("captain_id", "deputy_captain_id", "draft_order", "placement"):
        if not integer(payload[key], nullable=True):
            raise ValidationError(f"Invalid {key}.")
    for key in ("points", "total_draft_mmr"):
        if not integer(payload[key]):
            raise ValidationError(f"Invalid {key}.")
    for key in ("member_ids", "dropin_ids", "left_ids", "league_user_ids"):
        ids = payload[key]
        if (
            not isinstance(ids, list)
            or not all(type(pk) is int and pk > 0 for pk in ids)
            or ids != sorted(set(ids))
        ):
            raise ValidationError(f"{key} must be sorted distinct IDs.")
    context = payload["rating_context"]
    if not isinstance(context, dict) or set(context) != set(
        RatingContext.__annotations__
    ):
        raise ValidationError("Invalid rating context.")
    if (
        not all(
            integer(context[key], nullable=True)
            for key in ("organization_id", "league_id")
        )
        or context["game_type"] not in (1, 2)
        or type(context["game_type"]) is not int
    ):
        raise ValidationError("Invalid rating context values.")
    ids = set(payload["member_ids"])
    if payload["captain_id"] is not None:
        ids.add(payload["captain_id"])
    ratings = payload["draft_mmr_by_user_id"]
    if (
        not isinstance(ratings, dict)
        or set(ratings) != {str(pk) for pk in ids}
        or not all(type(value) is int and value >= 0 for value in ratings.values())
    ):
        raise ValidationError("Invalid draft ratings.")
    if sum(ratings.values()) != payload["total_draft_mmr"] or (
        context["organization_id"] is None and any(ratings.values())
    ):
        raise ValidationError("Invalid draft rating total.")
