"""Test-only Steam lookup stub and per-user reset for the Friend ID check E2E."""

from dataclasses import dataclass
from typing import Annotated, Final, Literal

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from common.utils import isTestEnvironment
from events.models import Event, EventSignup
from steam.services.account_lookup import (
    STEAM_LOOKUP_STUB_TTL,
    cached_exists_key,
    stub_key,
    unreachable_key,
    user_budget_key,
)
from tests.populate.constants import (
    STEAM_FRIEND_ID_CHECK_EVENT_NAME,
    STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_FLAGGED_PK,
    STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_LEGACY_PK,
    STEAM_FRIEND_ID_CHECK_NO_ID_PK,
    STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK,
)
from tests.populate.events import _ensure_self_made_signup

AccountId = Annotated[int, Field(ge=1)]


@dataclass(frozen=True)
class FriendIdCheckUser:
    friend_id: int | None
    replacement_friend_id: int | None = None
    not_found: bool = False
    signed_up: bool = False


FRIEND_ID_CHECK_USERS: Final[dict[int, FriendIdCheckUser]] = {
    STEAM_FRIEND_ID_CHECK_UNCHECKED_PK: FriendIdCheckUser(
        friend_id=STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
        replacement_friend_id=STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
    ),
    STEAM_FRIEND_ID_CHECK_NO_ID_PK: FriendIdCheckUser(
        friend_id=None,
        replacement_friend_id=STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID,
    ),
    STEAM_FRIEND_ID_CHECK_FLAGGED_PK: FriendIdCheckUser(
        friend_id=STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID, not_found=True
    ),
    STEAM_FRIEND_ID_CHECK_LEGACY_PK: FriendIdCheckUser(
        friend_id=STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID, signed_up=True
    ),
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK: FriendIdCheckUser(
        friend_id=STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID
    ),
}


class StubRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    account_id: AccountId
    result: Literal["exists", "missing", "unreachable"] | None
    reset_budget_user_id: AccountId | None = None


class ResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    user_pk: int


def _clear_lookup_keys(account_ids: list[int]) -> None:
    cache.delete_many(
        [
            key
            for account_id in account_ids
            for key in (
                stub_key(account_id),
                cached_exists_key(account_id),
                unreachable_key(account_id),
            )
        ]
    )


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def steam_lookup_stub(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=404)
    try:
        body = StubRequest.model_validate(request.data)
    except ValidationError as exc:
        return Response({"detail": exc.errors(include_url=False)}, status=400)
    cache.delete_many(
        [cached_exists_key(body.account_id), unreachable_key(body.account_id)]
    )
    if body.result is None:
        cache.delete(stub_key(body.account_id))
    else:
        cache.set(stub_key(body.account_id), body.result, STEAM_LOOKUP_STUB_TTL)
    if body.reset_budget_user_id is not None:
        cache.delete(user_budget_key(body.reset_budget_user_id))
    return Response({"ok": True})


def _restore_user(user: CustomUser, state: FriendIdCheckUser) -> None:
    user.steam_account_id = state.friend_id
    user.steamid = (
        None
        if state.friend_id is None
        else state.friend_id + CustomUser.STEAM_ID_64_BASE
    )
    user.steam_account_verified_at = None
    user.steam_account_verified_by = None
    user.steam_account_verified_org = None
    user.steam_account_exists_checked_at = None
    user.steam_account_not_found_at = timezone.now() if state.not_found else None
    user.steam_account_lookup_failed_at = None
    user.save(
        update_fields=[
            "steam_account_id",
            "steamid",
            *CustomUser.STEAM_VERIFICATION_FIELDS,
        ]
    )
    invalidate_after_commit(user)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_steam_friend_id_check_user(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=404)
    try:
        user_pk = ResetRequest.model_validate(request.data).user_pk
    except ValidationError as exc:
        return Response({"detail": exc.errors(include_url=False)}, status=400)
    state = FRIEND_ID_CHECK_USERS.get(user_pk)
    if state is None:
        return Response({"detail": "Not a Friend ID check user"}, status=400)
    user = CustomUser.objects.filter(pk=user_pk).first()
    if user is None:
        return Response({"detail": "Friend ID check user not populated"}, status=409)
    with transaction.atomic():
        _restore_user(user, state)
        event = Event.objects.filter(name=STEAM_FRIEND_ID_CHECK_EVENT_NAME).first()
        if event is not None:
            if state.signed_up:
                _ensure_self_made_signup(event, user)
            else:
                EventSignup.objects.filter(event=event, user=user).delete()
    cache.delete(user_budget_key(user_pk))
    _clear_lookup_keys(
        [
            account_id
            for account_id in (state.friend_id, state.replacement_friend_id)
            if account_id is not None
        ]
    )
    return Response({"ok": True})
