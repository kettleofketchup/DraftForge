"""Organization admin-team and member management API views."""

from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.cache_utils import invalidate_after_commit, invalidate_obj
from app.models import CustomUser
from app.permissions_steam import VerifyGrant
from common.game import GameType
from discordbot.server_management.hooks import roster_guard_active
from events.eligibility import (
    STEAM_ACCOUNT_ID_RANGE,
    admin_precheck_steam_account_id,
    apply_admin_steam_account_id,
    friend_id_error_status,
    refresh_unmet_requirements,
)
from league.models import LeagueUser
from league.permissions import has_league_staff_access
from org.discord_sync.fence import membership_fence
from org.discord_sync.gates import (
    check_scoped_grant,
    grant_fence,
    require_member_check,
    sync_enabled_for,
)
from org.discord_sync.lifecycle import activate_membership, ensure_active_for_protected
from org.member_resolution import member_nick, resolve_member_user
from org.mmr import (
    OrgMmrError,
    game_mmrs_prefetch,
    resolve_game_type,
    validate_org_mmr,
)
from org.mmr_official import apply_official_org_mmr
from org.models import Organization, OrgLog, OrgUser
from org.permissions import (
    has_org_admin_access,
    has_org_staff_access,
    is_org_owner,
    is_org_roster_admin,
)
from org.serializers import OrgUserSerializer
from tournament.models import Tournament
from user.querysets import with_user_profiles
from user.serializers import TournamentUserSerializer
from user.steam_accounts import (
    log_steam_verification_change,
    steam_account_id_conflict_payload,
    steam_account_id_holder,
)

ROSTER_GUARD_TEXT = "Server management is on for this org: an org admin must add you"


def _roster_guard(request: Request, org: Organization) -> Response | None:
    if roster_guard_active(org.pk) and not is_org_roster_admin(request.user, org):
        return Response(
            {"error": ROSTER_GUARD_TEXT, "code": "not_permitted"},
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def add_org_admin(request: Request, org_id: int) -> Response:
    """Add an admin to an organization. Requires owner or admin access."""
    try:
        org = Organization.objects.get(pk=org_id)
    except Organization.DoesNotExist:
        return Response(
            {"error": "Organization not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    with membership_fence(org.pk):
        org = Organization.objects.nocache().get(pk=org.pk)
        if not has_org_admin_access(request.user, org):
            return Response(
                {"error": "You do not have permission to manage this organization"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if (refused := _roster_guard(request, org)) is not None:
            return refused

        user_id = request.data.get("user_id")
        if not user_id:
            return Response(
                {"error": "user_id is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            user = CustomUser.objects.get(pk=user_id)
        except CustomUser.DoesNotExist:
            return Response(
                {"error": "User not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Don't add owner as admin
        if org.owner_id == user.pk:
            return Response(
                {"error": "Owner cannot be added as admin"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        org.admins.add(user)
        OrgUser.objects.get_or_create(user=user, organization=org)
        ensure_active_for_protected(org, user)
        invalidate_obj(org)

        OrgLog.objects.create(
            organization=org,
            actor=request.user,
            action="add_admin",
            target_user=user,
        )

        return Response(
            {"status": "added", "user": TournamentUserSerializer(user).data}
        )


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def remove_org_admin(request: Request, org_id: int, user_id: int) -> Response:
    """Remove an admin from an organization. Requires owner access."""
    try:
        org = Organization.objects.get(pk=org_id)
    except Organization.DoesNotExist:
        return Response(
            {"error": "Organization not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    with membership_fence(org.pk):
        org = Organization.objects.nocache().get(pk=org.pk)
        # Only owner or superuser can remove admins
        if not (is_org_owner(request.user, org) or request.user.is_superuser):
            return Response(
                {"error": "Only owner can remove admins"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if (refused := _roster_guard(request, org)) is not None:
            return refused

        try:
            user = CustomUser.objects.get(pk=user_id)
        except CustomUser.DoesNotExist:
            return Response(
                {"error": "User not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        org.admins.remove(user)
        invalidate_obj(org)

        OrgLog.objects.create(
            organization=org,
            actor=request.user,
            action="remove_admin",
            target_user=user,
        )

        return Response({"status": "removed"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def add_org_staff(request: Request, org_id: int) -> Response:
    """Add staff to an organization. Requires owner or admin access."""
    try:
        org = Organization.objects.get(pk=org_id)
    except Organization.DoesNotExist:
        return Response(
            {"error": "Organization not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    with grant_fence(org):
        org = Organization.objects.nocache().get(pk=org.pk)
        if not has_org_admin_access(request.user, org):
            return Response(
                {"error": "You do not have permission to manage this organization"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if (refused := _roster_guard(request, org)) is not None:
            return refused

        user_id = request.data.get("user_id")
        if not user_id:
            return Response(
                {"error": "user_id is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            user = CustomUser.objects.get(pk=user_id)
        except CustomUser.DoesNotExist:
            return Response(
                {"error": "User not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        check_scoped_grant(org, user)
        org.staff.add(user)
        OrgUser.objects.get_or_create(user=user, organization=org)
        invalidate_obj(org)

        OrgLog.objects.create(
            organization=org,
            actor=request.user,
            action="add_staff",
            target_user=user,
        )

        return Response(
            {"status": "added", "user": TournamentUserSerializer(user).data}
        )


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def remove_org_staff(request: Request, org_id: int, user_id: int) -> Response:
    """Remove staff from an organization. Requires owner or admin access."""
    try:
        org = Organization.objects.get(pk=org_id)
    except Organization.DoesNotExist:
        return Response(
            {"error": "Organization not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    with membership_fence(org.pk):
        org = Organization.objects.nocache().get(pk=org.pk)
        if not has_org_admin_access(request.user, org):
            return Response(
                {"error": "You do not have permission to manage this organization"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if (refused := _roster_guard(request, org)) is not None:
            return refused

        try:
            user = CustomUser.objects.get(pk=user_id)
        except CustomUser.DoesNotExist:
            return Response(
                {"error": "User not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        org.staff.remove(user)
        invalidate_obj(org)

        OrgLog.objects.create(
            organization=org,
            actor=request.user,
            action="remove_staff",
            target_user=user,
        )

        return Response({"status": "removed"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def transfer_org_ownership(request: Request, org_id: int) -> Response:
    """Transfer organization ownership. Requires owner or superuser access."""
    try:
        org = Organization.objects.get(pk=org_id)
    except Organization.DoesNotExist:
        return Response(
            {"error": "Organization not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    with membership_fence(org.pk):
        org = Organization.objects.nocache().get(pk=org.pk)
        # Only owner or superuser can transfer ownership
        if not (is_org_owner(request.user, org) or request.user.is_superuser):
            return Response(
                {"error": "Only owner or site admin can transfer ownership"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if (refused := _roster_guard(request, org)) is not None:
            return refused

        new_owner_id = request.data.get("user_id")
        if not new_owner_id:
            return Response(
                {"error": "user_id is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            new_owner = CustomUser.objects.get(pk=new_owner_id)
        except CustomUser.DoesNotExist:
            return Response(
                {"error": "User not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # New owner must be an admin (or current owner can transfer to anyone)
        if (
            not org.admins.filter(pk=new_owner.pk).exists()
            and not request.user.is_superuser
        ):
            return Response(
                {"error": "New owner must be an existing admin"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_owner = org.owner

        org.owner = new_owner
        org.save(update_fields=["owner"])

        # Remove new owner from admins (owner is separate role)
        org.admins.remove(new_owner)

        # Add old owner as admin (if they existed)
        if old_owner:
            org.admins.add(old_owner)

        ensure_active_for_protected(org, new_owner)
        if old_owner:
            ensure_active_for_protected(org, old_owner)
        invalidate_obj(org)

        OrgLog.objects.create(
            organization=org,
            actor=request.user,
            action="transfer_ownership",
            target_user=new_owner,
            details={"previous_owner_id": old_owner.pk if old_owner else None},
        )

        return Response(
            {
                "status": "transferred",
                "new_owner": TournamentUserSerializer(new_owner).data,
            }
        )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def add_org_member(request: Request, org_id: int) -> Response:
    """Add a member to an organization. Creates OrgUser record."""
    org = get_object_or_404(Organization, pk=org_id)

    if not has_org_staff_access(request.user, org):
        return Response(
            {"error": "You do not have permission"},
            status=status.HTTP_403_FORBIDDEN,
        )

    result = resolve_member_user(request.data, org=org)
    if isinstance(result, Response):
        return result
    user, member = result

    with grant_fence(org):
        member_row = (
            OrgUser.objects.nocache()
            .select_for_update()
            .filter(user=user, organization=org)
            .first()
        )
        if member_row is not None and member_row.is_active:
            return Response(
                {"error": "User is already a member of this organization"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        reactivated = member_row is not None
        if member_row is None:
            OrgUser.objects.create(
                user=user, organization=org, guild_nickname=member_nick(member)
            )
        else:
            current_user = CustomUser.objects.nocache().get(pk=user.pk)
            if current_user.discordId and sync_enabled_for(org.pk):
                require_member_check(org, current_user)
            activate_membership(
                org, user, origin="manual", nickname=member_nick(member)
            )
        invalidate_after_commit(user)
        OrgLog.objects.create(
            organization=org,
            actor=request.user,
            action="add_member",
            target_user=user,
        )
    payload = {"status": "added", "user": TournamentUserSerializer(user).data}
    if reactivated:
        payload["reactivated"] = True
    return Response(payload)


LEAGUE_STAFF_FIELDS = frozenset({"game_mmrs", "mmr", "mmr_game_type"})


def _league_staff_tournament(request: Request, org: Organization) -> Tournament | None:
    """The ?tournament_id= tournament when the user staffs its league in this org.

    League staff edit only org MMR, and only for players of that tournament.
    """
    tournament_id = _query_int(request.query_params.get("tournament_id"))
    if tournament_id is None:
        return None
    tournament = (
        Tournament.objects.select_related("league")
        .filter(pk=tournament_id, league__organization=org)
        .first()
    )
    if tournament is None or not has_league_staff_access(
        request.user, tournament.league
    ):
        return None
    return tournament


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def update_org_user(request: Request, org_id: int, org_user_id: int) -> Response:
    """Update an OrgUser and/or its underlying CustomUser.

    Org MMR is written per game via ``game_mmrs`` (or ``mmr`` + ``mmr_game_type``).
    Base user fields (nickname, steam_account_id, etc.) are forwarded
    to the CustomUser model so edits from the org page work end-to-end.
    """
    org = get_object_or_404(Organization, pk=org_id)

    league_tournament: Tournament | None = None
    if not has_org_staff_access(request.user, org):
        league_tournament = _league_staff_tournament(request, org)
        if league_tournament is None or set(request.data) - LEAGUE_STAFF_FIELDS:
            return Response(
                {"error": "You do not have permission"},
                status=status.HTTP_403_FORBIDDEN,
            )

    org_user = get_object_or_404(
        with_user_profiles(OrgUser.objects.active(), "user", dota=True),
        pk=org_user_id,
        organization=org,
    )
    if (
        league_tournament is not None
        and not league_tournament.users.filter(pk=org_user.user_id).exists()
    ):
        return Response(
            {"error": "You do not have permission"},
            status=status.HTTP_403_FORBIDDEN,
        )

    mmr_changes = _parse_mmr_patch(request.data)
    if isinstance(mmr_changes, str):
        return Response({"error": mmr_changes}, status=status.HTTP_400_BAD_REQUEST)

    # --- Base CustomUser fields ---
    user = org_user.user
    user_updated = False
    verify_grant: VerifyGrant | None = None
    if "nickname" in request.data:
        nickname = request.data["nickname"]
        if nickname == "" or nickname == "null":
            nickname = None
        if user.nickname != nickname:
            user.nickname = nickname
            user_updated = True
    if "steam_account_id" in request.data:
        new_id = _coerce_steam_account_id(request.data["steam_account_id"])
        if isinstance(new_id, Response):
            return new_id
        if new_id is not None:
            holder = steam_account_id_holder(new_id, exclude_pk=user.pk)
            if holder is not None:
                return Response(
                    steam_account_id_conflict_payload(new_id, holder),
                    status=status.HTTP_409_CONFLICT,
                )
        if user.steam_account_id != new_id:
            try:
                admin_precheck_steam_account_id(user, new_id, actor=request.user)
            except ValidationError as exc:
                return Response(
                    {"error": exc.messages[0], "code": exc.code},
                    status=friend_id_error_status(exc.code),
                )
            verify_grant = apply_admin_steam_account_id(
                user, new_id, actor=request.user
            )
            user_updated = True

    # --- Positions (nested FK) ---
    positions_data = request.data.get("positions")
    if positions_data and isinstance(positions_data, dict):
        positions_instance = user.positions
        for key in ("carry", "mid", "offlane", "soft_support", "hard_support"):
            if key in positions_data:
                val = int(positions_data[key])
                if getattr(positions_instance, key) != val:
                    setattr(positions_instance, key, val)
                    user_updated = True
        if user_updated:
            positions_instance.save()

    if not mmr_changes and not user_updated:
        return Response(
            {"error": "No valid fields to update"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    with transaction.atomic():
        for game_type, value in mmr_changes.items():
            apply_official_org_mmr(
                org_user,
                game_type,
                value or 0,
                actor=request.user,
                source="org_user_patch",
            )
        if user_updated:
            user.save()  # Full save triggers steamid sync
            if verify_grant is not None:
                log_steam_verification_change(
                    user, request.user, verify_grant.org_id, True
                )
            refresh_unmet_requirements(org_user)
            league_users = LeagueUser.objects.filter(org_user=org_user).select_related(
                "league"
            )
            invalidate_after_commit(
                org_user,
                org,
                *user.tournaments.all(),
                *league_users,
                *(lu.league for lu in league_users),
            )

    written = (
        with_user_profiles(
            OrgUser.objects.nocache(), "user", dota=True, steam_verified_org=True
        )
        .prefetch_related(game_mmrs_prefetch(fresh=True))
        .get(pk=org_user.pk)
    )
    context_game = resolve_game_type(_query_int(request.query_params.get("game_type")))
    return Response(
        OrgUserSerializer(
            written,
            context={
                "game_type": context_game,
                "include_game_mmrs": True,
                "include_steam_verified_org": True,
            },
        ).data
    )


def _coerce_steam_account_id(value: Any) -> int | None | Response:
    if value is None or value == "" or value == "null":
        return None
    if not isinstance(value, bool):
        try:
            account_id = int(str(value).strip())
        except ValueError:
            pass
        else:
            if account_id in STEAM_ACCOUNT_ID_RANGE:
                return account_id
            return Response(
                {
                    "error": "Friend ID must be between 1 and "
                    f"{STEAM_ACCOUNT_ID_RANGE.stop - 1}.",
                    "code": "invalid_friend_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
    return Response(
        {"error": "Friend ID must be a number.", "code": "invalid_friend_id"},
        status=status.HTTP_400_BAD_REQUEST,
    )


BARE_MMR_ERROR = "mmr requires mmr_game_type; reload the page"


def _query_int(raw: str | None) -> int | None:
    try:
        return int(raw) if raw is not None else None
    except ValueError:
        return None


def _valid_game_type(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value in GameType.values else None


def _parse_mmr_patch(data: Any) -> dict[int, int | None] | str:
    changes: dict[int, int | None] = {}
    if "game_mmrs" in data:
        raw = data["game_mmrs"]
        if not isinstance(raw, dict):
            return "game_mmrs must be an object of game_type to mmr"
        for key, value in raw.items():
            key_str = str(key)
            game = (
                _valid_game_type(int(key_str))
                if key_str.isascii() and key_str.isdigit()
                else None
            )
            if game is None:
                return f"Unknown game_type: {key!r}"
            changes[game] = value
    if "mmr" in data:
        if data.get("mmr_game_type") is None:
            return BARE_MMR_ERROR
        game = _valid_game_type(data["mmr_game_type"])
        if game is None:
            return f"Unknown game_type: {data['mmr_game_type']!r}"
        if game in changes and changes[game] != data["mmr"]:
            return "mmr and game_mmrs disagree for the same game"
        changes[game] = data["mmr"]
    for game, value in changes.items():
        try:
            validate_org_mmr(game, value)
        except OrgMmrError as exc:
            return str(exc)
    return changes
