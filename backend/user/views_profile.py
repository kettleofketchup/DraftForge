from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from events.eligibility import (
    friend_id_error_status,
    precheck_friend_id,
    recheck_stored_friend_id,
    refresh_members_eligibility,
    refuse_verified_friend_id_change,
    stamp_new_friend_id_lookup,
    validate_friend_id,
)
from org.models import OrgUser
from telemetry.logging import get_logger
from user.models import PositionsModel
from user.serializers import (
    PositionsSerializer,
    UserSerializer,
)

log = get_logger(__name__)

DUPLICATE_FRIEND_ID_BODY: dict[str, str] = {
    "error": "This Friend ID is already linked to another account"
}


def _friend_id_error(exc: ValidationError) -> Response:
    if exc.code == "duplicate_friend_id":
        return Response(DUPLICATE_FRIEND_ID_BODY, status=status.HTTP_409_CONFLICT)
    return Response(
        {"error": exc.messages[0], "code": exc.code},
        status=friend_id_error_status(exc.code),
    )


class ProfileUpdateSerializer(serializers.Serializer):
    positions = PositionsSerializer(many=False, required=False)
    nickname = serializers.CharField(required=False, allow_blank=True, max_length=100)
    steam_account_id = serializers.IntegerField(required=False, allow_null=True)


@api_view(["post"])
@permission_classes([IsAuthenticated])
def profile_update(request: Request) -> Response:
    user = request.user
    if user.is_anonymous or not user.is_authenticated:
        return Response({"error": "Unauthorized"}, status=401)

    serializer = ProfileUpdateSerializer(data=request.data)
    log.debug(
        "profile_update_request", system="user", subsystem="functions", user_id=user.pk
    )
    if serializer.is_valid():
        positions = serializer.validated_data.get("positions", None)
        steam_account_id = serializer.validated_data.get("steam_account_id", None)
        nickname = serializer.validated_data.get("nickname", None)

    else:
        return Response(serializer.errors, status=400)
    log.debug(
        "profile_update_validated",
        system="user",
        subsystem="functions",
        user_id=user.pk,
    )
    if steam_account_id is not None:
        try:
            refuse_verified_friend_id_change(user, steam_account_id, actor=user)
            if steam_account_id != user.steam_account_id:
                precheck_friend_id(str(steam_account_id), user, allow_change=True)
            elif user.steam_account_not_found:
                recheck_stored_friend_id(user, explicit=True)
        except ValidationError as exc:
            return _friend_id_error(exc)

    # DotaUserProfile.positions is SET_NULL, so the shim getter can be None.
    # Create on demand to match the prior null=False behavior.
    if user.positions is None:
        user.positions = PositionsModel.objects.create()

    try:
        posObj = PositionsModel.objects.get(pk=user.positions.pk)

    except PositionsModel.DoesNotExist:
        return Response({"error": "Positions not found"}, status=404)

    if positions is not None:
        # Update the existing position object's fields
        for field, value in positions.items():
            setattr(posObj, field, value)
        user.positions = posObj
    if nickname is not None:
        user.nickname = nickname
    log.debug(
        "profile_update_fields",
        system="user",
        subsystem="functions",
        user_id=user.pk,
        has_positions=positions is not None,
        has_steam_account_id=steam_account_id is not None,
        has_nickname=nickname is not None,
    )
    old_steam_id: int | None = user.steam_account_id
    was_verified: bool = user.steam_account_verified
    new_id: int | None = None
    try:
        with transaction.atomic():
            if steam_account_id is not None:
                new_id = validate_friend_id(
                    str(steam_account_id), user, allow_change=True
                )
                if new_id is not None:
                    user.steam_account_id = new_id
                    stamp_new_friend_id_lookup(user, new_id)
            posObj.save()
            user.save()
    except ValidationError as exc:
        user.refresh_from_db()
        return _friend_id_error(exc)
    except IntegrityError:
        user.refresh_from_db()
        return Response(DUPLICATE_FRIEND_ID_BODY, status=status.HTTP_409_CONFLICT)

    if new_id is not None:
        log.info(
            "profile_steam_friend_id_changed",
            system="user",
            subsystem="functions",
            user_id=user.pk,
            old_steam_account_id=old_steam_id,
            new_steam_account_id=new_id,
            was_verified=was_verified,
        )
    if new_id is not None or nickname is not None:
        refresh_members_eligibility(list(OrgUser.objects.nocache().filter(user=user)))
    return Response(UserSerializer(user).data, status=201)
