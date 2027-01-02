"""Internal endpoints for batched Discord-avatar refresh.

Worker flow (see `user/tasks/avatar_refresh.py::refresh_avatars_batched`):

  1. GET  /api/internal/users/discord-linked/      list candidate users
  2. GET  /api/internal/orgs/discord-guild-ids/    list guilds to fetch
  3. (worker calls Discord guild-members API directly per guild)
  4. POST /api/internal/users/avatars/bulk-update/ send diffed updates

These endpoints live in the `user` app (tests: `user/tests/test_internal_avatar.py`).
All require InternalServiceAuth.
"""

from typing import Any

from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.cache_utils import invalidate_after_commit, invalidate_obj
from common.internal_api.auth import InternalServiceAuth, IsInternalService
from org.models import Organization
from telemetry.logging import get_logger
from user.models import BaseUserProfile

log = get_logger(__name__)

_auth = [InternalServiceAuth]
_perm = [IsInternalService]


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def list_discord_linked_users(request: Request) -> Response:
    """Return every Discord-linked CustomUser as a flat list.

    Unlike list_users_for_avatar_check (which is paged for per-user
    refresh), this endpoint exists for the batched refresh task that
    builds a single discord_id→avatar_hash map in memory. Returns the
    four fields the task needs (pk, discord_id, avatar, username).
    """
    User = get_user_model()
    # avatar lives on base_profile, not CustomUser. Use the relation
    # path in .values() — Django will JOIN BaseUserProfile in.
    rows = list(
        User.objects.filter(discordId__isnull=False)
        .exclude(discordId="")
        .values("pk", "discordId", "base_profile__avatar", "username")
    )
    log.debug(
        "avatars_discord_linked_listed",
        system="avatars",
        subsystem="endpoint",
        count=len(rows),
    )
    return Response(
        [
            {
                "pk": r["pk"],
                "discord_id": r["discordId"],
                "avatar": r["base_profile__avatar"],
                "username": r["username"],
            }
            for r in rows
        ]
    )


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def list_discord_guild_ids(request: Request) -> Response:
    """Return distinct Discord guild IDs across all Organizations.

    Used by batched avatar refresh to know which guilds to call
    `get_discord_members_data` against.
    """
    # Organization has Meta.ordering — leaving it in the queryset would
    # add the ordering columns to the SELECT and defeat .distinct().
    guild_ids = list(
        Organization.objects.filter(discord_server_id__isnull=False)
        .exclude(discord_server_id="")
        .order_by()
        .values_list("discord_server_id", flat=True)
        .distinct()
    )
    log.debug(
        "avatars_discord_guilds_listed",
        system="avatars",
        subsystem="endpoint",
        count=len(guild_ids),
    )
    return Response({"guild_ids": guild_ids})


def _validated_avatar_updates(
    raw: list[Any],
) -> tuple[list[dict[str, Any]], Response | None]:
    """Return (cleaned_list, error_response) for a bulk-avatar-update body.

    Cleans `raw` into a flat list of `{pk: int, avatar: str|None}`.
    Each item must be a dict with an integer `pk`. Any failure returns
    a 400 Response and an empty list — never a partially-built result.
    """
    cleaned = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            return [], Response(
                {"error": f"updates[{i}] must be an object"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # bool is a subclass of int in Python — reject it explicitly so
        # `{"pk": True}` doesn't sneak through as pk=1.
        pk = item.get("pk")
        if not isinstance(pk, int) or isinstance(pk, bool):
            return [], Response(
                {"error": f"updates[{i}].pk must be an integer"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        cleaned.append({"pk": pk, "avatar": item.get("avatar")})
    return cleaned, None


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def bulk_update_user_avatars(request: Request) -> Response:
    """Bulk-update avatar hashes by user pk.

    Body: {"updates": [{"pk": <int>, "avatar": <str|null>}, ...]}

    Performs a single bulk_update with batch_size=500 and per-row
    `invalidate_obj` calls (bulk_update bypasses signals so cacheops
    needs an explicit nudge). Per-row instead of `invalidate_model` so
    we only evict rows that actually changed — CustomUser is a hot
    model, and a model-wide wipe on every daily avatar refresh would
    cold-start every authenticated request's user cache. The per-row
    cost is one tiny Redis DEL per user; for the typical 5–50 changed
    avatars per daily run that's cheaper than scanning + deleting all
    User-tagged cache keys.
    """
    User = get_user_model()
    updates = request.data.get("updates")
    if not isinstance(updates, list):
        return Response(
            {"error": "updates must be a list of {pk, avatar} objects"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not updates:
        return Response({"updated": 0})

    # Validate every item *before* building any User instances or hitting
    # the DB. Avoids "we got through 9 items then bailed on item 10."
    cleaned, err = _validated_avatar_updates(updates)
    if err is not None:
        log.warning(
            "avatars_bulk_update_invalid_payload",
            system="avatars",
            subsystem="endpoint",
            count=len(updates),
        )
        return err

    # avatar lives on BaseUserProfile, not CustomUser. Bulk-update the
    # profile rows directly; the property on CustomUser proxies reads through
    # to base_profile.avatar. We need both: load each BaseUserProfile, set its
    # avatar field, then bulk_update on BaseUserProfile.
    pks = [u["pk"] for u in cleaned]
    bp_by_user = {
        bp.user_id: bp for bp in BaseUserProfile.objects.filter(user_id__in=pks)
    }

    to_update = []
    affected_user_pks = []
    for u in cleaned:
        bp = bp_by_user.get(u["pk"])
        if bp is None:
            # User row exists but base_profile wasn't auto-created yet
            # (rare — CustomUser.save() should have created it). Skip;
            # the next user.save() will fill it.
            continue
        bp.avatar = u["avatar"]
        to_update.append(bp)
        affected_user_pks.append(u["pk"])

    if to_update:
        BaseUserProfile.objects.bulk_update(to_update, ["avatar"], batch_size=500)

    # Per-row invalidation: bulk_update bypasses post_save signals, so cacheops
    # needs an explicit nudge. Evict BOTH the base_profile row (the storage)
    # AND the user row (UserSerializer.avatar sources from base_profile, so
    # the user row's cached payloads now reference stale data too).
    for bp in to_update:
        invalidate_obj(bp)
    for pk in affected_user_pks:
        invalidate_obj(User(pk=pk))
    log.info(
        "avatars_bulk_updated",
        system="avatars",
        subsystem="endpoint",
        updated=len(to_update),
        requested=len(cleaned),
    )
    return Response({"updated": len(to_update)})


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def list_users_for_avatar_check(request: Request) -> Response:
    """Return users with Discord IDs for avatar validation.

    Query params:
        has_avatar: "true" (only users with existing avatar) or "false"
        limit: max results (default 100)
        offset: pagination offset (default 0)
    """

    User = get_user_model()

    qs = User.objects.filter(discordId__isnull=False)

    has_avatar = request.query_params.get("has_avatar")
    # avatar lives on base_profile; ORM filters need the relation path
    if has_avatar == "true":
        qs = qs.exclude(base_profile__avatar__isnull=True).exclude(
            base_profile__avatar=""
        )
    elif has_avatar == "false":
        qs = qs.filter(
            Q(base_profile__avatar__isnull=True) | Q(base_profile__avatar="")
        )

    limit = int(request.query_params.get("limit", 100))
    offset = int(request.query_params.get("offset", 0))

    users = qs[offset : offset + limit]
    return Response(
        [
            {
                "pk": u.pk,
                "discord_id": u.discordId,
                "avatar": u.avatar,
                "username": u.username,
            }
            for u in users
        ]
    )


@api_view(["PATCH"])
@authentication_classes(_auth)
@permission_classes(_perm)
def update_user_avatar(request: Request, pk: int) -> Response:
    """Update a user's avatar hash.

    Body: {"avatar": "new_avatar_hash"} or {"avatar": null} to clear.
    """

    User = get_user_model()

    try:
        user = User.objects.get(pk=pk)
    except User.DoesNotExist:
        return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

    # Discord avatar hashes are 32 chars (or 34 with the `a_` animated prefix).
    # Cap at 64 to defend the TextField from accidental URL/blob payloads —
    # this endpoint is internal-only but the only celery-driven ingress for
    # avatar refresh, so a sanity cap closes a tail-risk.
    avatar = request.data.get("avatar")
    if avatar is not None:
        if not isinstance(avatar, str):
            return Response(
                {"error": "avatar must be a string or null"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(avatar) > 64:
            return Response(
                {"error": "avatar exceeds 64 characters"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # avatar setter persists + invalidates base_profile; also evict the user
    # row since UserSerializer.avatar reads through base_profile.
    user.avatar = avatar
    invalidate_after_commit(user)

    return Response({"pk": user.pk, "avatar": user.avatar})
