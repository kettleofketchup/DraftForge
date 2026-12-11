"""Test-only Steam lookup stub and per-user reset for the Friend ID check E2E."""

from typing import Annotated, Literal

from django.core.cache import cache
from django.db import transaction
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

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
    STEAM_FRIEND_ID_CHECK_USERS,
)
from tests.populate.events import (
    ensure_friend_id_check_signup,
    restore_friend_id_check_user,
)

AccountId = Annotated[int, Field(ge=1)]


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
    state = STEAM_FRIEND_ID_CHECK_USERS.get(user_pk)
    if state is None:
        return Response({"detail": "Not a Friend ID check user"}, status=400)
    user = CustomUser.objects.filter(pk=user_pk).first()
    if user is None:
        return Response({"detail": "Friend ID check user not populated"}, status=409)
    with transaction.atomic():
        restore_friend_id_check_user(user, state)
        event = Event.objects.filter(name=STEAM_FRIEND_ID_CHECK_EVENT_NAME).first()
        if event is not None:
            if state.signed_up:
                ensure_friend_id_check_signup(event, user)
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
