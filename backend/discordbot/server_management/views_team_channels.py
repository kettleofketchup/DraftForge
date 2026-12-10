"""Team voice channel actions on tournament and event pages."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any
from uuid import UUID

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import transaction
from django.shortcuts import get_object_or_404
from pydantic import ValidationError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from discordbot.models_server_management import (
    LIVE_STATES,
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordServerManagement,
)
from discordbot.server_management import channels_service, jobs
from discordbot.server_management.authority import (
    GuildReadError,
    channel_by_id,
    children_of,
    read_guild_snap,
)
from discordbot.server_management.channel_tasks import (
    create_team_channels,
    remove_team_channels,
)
from discordbot.server_management.channels_service import Scope
from discordbot.server_management.checks import (
    ManagementConflict,
    require_fresh_guild,
)
from discordbot.server_management.constants import (
    CATEGORY_CHILD_LIMIT,
    scope_job_key,
)
from discordbot.server_management.hooks import publish_task
from discordbot.server_management.move_tasks import move_players
from discordbot.server_management.schemas_channels import (
    ChannelJobOutcome,
    ChannelRef,
    CreateTeamChannelsRequest,
    JobAccepted,
    JobStatus,
    MoveOutcome,
    MoveRequest,
    ScopeKind,
    TeamChannelCategory,
    TeamChannelMember,
    TeamChannelRecord,
    TeamChannelsResponse,
    TeamChannelTeam,
)
from discordbot.server_management.views import (
    ApiError,
    _error_response,
    parse_body,
    read_error,
)
from events.models import Event
from org.models import Organization
from org.permissions import has_org_staff_access
from telemetry.logging import get_logger
from tournament.models import Tournament

log = get_logger(__name__)

ViewerUser = CustomUser | AnonymousUser
State = DiscordServerManagement.State
RecordState = DiscordManagedChannel.State
_LOG = {"system": "discord", "subsystem": "server_management"}


def handle_api_errors(fn: Callable[..., Response]) -> Callable[..., Response]:
    @wraps(fn)
    def wrapped(request: Request, *args: Any, **kwargs: Any) -> Response:
        try:
            return fn(request, *args, **kwargs)
        except ApiError as exc:
            return _error_response(exc)

    return wrapped


@dataclass(frozen=True)
class _ScopeCtx:
    scope: Scope
    owner: Tournament | Event
    org: Organization | None


def _resolve(kind: ScopeKind, pk: int) -> _ScopeCtx:
    owner: Tournament | Event
    if kind == "event":
        event = get_object_or_404(Event.objects.nocache(), pk=pk)
        if event.tournament_id is None:
            owner = event
        else:
            owner = get_object_or_404(
                Tournament.objects.nocache().select_related("league"),
                pk=event.tournament_id,
            )
    else:
        owner = get_object_or_404(
            Tournament.objects.nocache().select_related("league"), pk=pk
        )
    scope: Scope = (
        ("tournament", owner.pk) if isinstance(owner, Tournament) else ("event", pk)
    )
    org_id = channels_service.scope_org_id(owner)
    org = (
        Organization.objects.nocache().filter(pk=org_id).first()
        if org_id is not None
        else None
    )
    return _ScopeCtx(scope, owner, org)


def _authorize(user: ViewerUser, ctx: _ScopeCtx) -> DiscordServerManagement | None:
    if ctx.org is None or not channels_service.can_manage_discord_channels(
        user, ctx.owner, require_enabled=False
    ):
        raise ApiError(403, "not_permitted")
    return DiscordServerManagement.objects.filter(organization=ctx.org).first()


def _writable(
    user: ViewerUser, ctx: _ScopeCtx
) -> tuple[DiscordServerManagement, Organization, str]:
    row = _authorize(user, ctx)
    assert ctx.org is not None
    try:
        guild_id = require_fresh_guild(row, ctx.org)
    except ManagementConflict as exc:
        raise ApiError(409, exc.code) from None
    assert row is not None
    if row.state != State.ENABLED:
        raise ApiError(409, "management_disabled")
    return row, ctx.org, guild_id


def job_status(entry: dict[str, Any]) -> JobStatus:
    report = [e for e in entry.get("report") or [] if isinstance(e, dict)]
    moves: list[MoveOutcome] = []
    channels: list[ChannelJobOutcome] = []
    for item in report:
        try:
            if str(entry["kind"]).startswith("move_"):
                moves.append(MoveOutcome.model_validate(item))
            else:
                channels.append(ChannelJobOutcome.model_validate(item))
        except ValidationError:
            continue
    return JobStatus(
        job_id=entry["job_id"],
        kind=entry["kind"],
        state=entry["state"],
        progress=entry.get("progress"),
        total=entry.get("total"),
        error=entry.get("error"),
        moves=moves,
        channels=channels,
    )


def _active_job(scope: Scope) -> JobStatus | None:
    holder = cache.get(scope_job_key(*scope))
    entry = jobs.get_job(holder) if isinstance(holder, str) else None
    return job_status(entry) if entry else None


def _lobby_ref(
    category: DiscordManagedCategory | None,
    records: list[DiscordManagedChannel],
    guild_id: str | None,
) -> ChannelRef | None:
    lobby_id = category.lobby_channel_id if category else None
    if not lobby_id:
        return None
    name = next((r.name for r in records if r.channel_id == lobby_id), None)
    if name is None and guild_id:
        try:
            found = channel_by_id(read_guild_snap(guild_id), lobby_id)
        except GuildReadError:
            found = None
        name = str((found or {}).get("name") or "") or None
    return ChannelRef(id=lobby_id, name=name or lobby_id)


def _record(record: DiscordManagedChannel) -> TeamChannelRecord:
    code = (record.last_error or {}).get("code")
    return TeamChannelRecord(
        id=record.pk,
        kind=record.kind,
        state=record.state,
        name=record.name,
        channel_id=record.channel_id,
        parent_id=record.parent_id,
        user_limit=record.user_limit,
        team_pk=record.team_id,
        event_team_pk=record.event_team_id,
        delete_after=record.delete_after,
        delete_attempts=record.delete_attempts,
        last_error=str(code) if code else None,
    )


def _team_channels(
    ctx: _ScopeCtx, row: DiscordServerManagement | None
) -> TeamChannelsResponse:
    scope = ctx.scope
    owner = ctx.owner
    enabled = bool(
        row is not None
        and ctx.org is not None
        and row.state == State.ENABLED
        and row.is_verified_fresh(ctx.org.discord_server_id)
    )
    categories = (
        list(
            row.categories.filter(
                state=DiscordManagedCategory.State.ACTIVE, guild_id=row.guild_id
            ).order_by("pk")
        )
        if row is not None and row.guild_id
        else []
    )
    records = list(
        DiscordManagedChannel.objects.filter(channels_service.scope_filter(scope))
        .exclude(state=RecordState.DELETED)
        .order_by("pk")
    )
    teams = channels_service.scope_teams(scope)
    members = channels_service.members_by_team(scope, teams)
    size = channels_service.clamp_team_size(owner.people_per_team)
    live_by_team = {
        (r.team_id or r.event_team_id): r.pk
        for r in records
        if r.kind == DiscordManagedChannel.Kind.TEAM_VOICE and r.state in LIVE_STATES
    }
    is_tournament = scope[0] == "tournament"
    category_id = channels_service.scope_category_channel_id(scope)
    category = next((c for c in categories if c.channel_id == category_id), None)
    return TeamChannelsResponse(
        scope_kind=scope[0],
        scope_id=scope[1],
        enabled=enabled,
        can_manage=enabled,
        in_progress=isinstance(owner, Tournament) and owner.state == "in_progress",
        category_id=category_id,
        lobby=_lobby_ref(category, records, row.guild_id if row else None),
        categories=[
            TeamChannelCategory(
                id=c.pk,
                channel_id=c.channel_id,
                name=c.name or c.channel_id,
                lobby_channel_id=c.lobby_channel_id,
            )
            for c in categories
        ],
        teams=[
            TeamChannelTeam(
                team_pk=team.pk if is_tournament else None,
                event_team_pk=None if is_tournament else team.pk,
                name=team.name,
                size=size,
                record_id=live_by_team.get(team.pk),
                members=[
                    TeamChannelMember(user_pk=m.user_pk, linked=bool(m.discord_id))
                    for m in members.get(team.pk, [])
                ],
            )
            for team in teams
        ],
        records=[_record(r) for r in records],
        job=_active_job(scope),
    )


def _lock(
    ctx: _ScopeCtx, org: Organization, user: ViewerUser, kind: jobs.JobKind
) -> str:
    job_id = jobs.create_job(kind, org.pk, user.pk, scope=ctx.scope)
    if not jobs.acquire_scope_lock(ctx.scope, job_id):
        cache.delete(jobs.job_key(job_id))
        raise ApiError(409, "job_in_progress")
    return job_id


def _abort(ctx: _ScopeCtx, job_id: str, error: str) -> None:
    jobs.release_scope_lock(ctx.scope, job_id)
    jobs.fail_job(job_id, error)


def _start(ctx: _ScopeCtx, job_id: str, task: Any, args: list[Any]) -> None:
    try:
        publish_task(task, args, 0)
    except Exception:
        log.warning(
            "dsm_job_enqueue_failed",
            job_id=job_id,
            scope=ctx.scope[0],
            scope_id=ctx.scope[1],
            exc_info=True,
            **_LOG,
        )
        _abort(ctx, job_id, "enqueue_failed")
        raise ApiError(503, "enqueue_failed") from None


def _category_room(
    ctx: _ScopeCtx, category: DiscordManagedCategory, guild_id: str, lobby: bool
) -> None:
    try:
        snap = read_guild_snap(guild_id, refresh=True)
    except GuildReadError as exc:
        raise read_error(exc) from None
    live = channels_service.live_team_ids(ctx.scope)
    new = sum(1 for t in channels_service.scope_teams(ctx.scope) if t.pk not in live)
    if lobby and not category.lobby_channel_id:
        new += 1
    if len(children_of(snap, category.channel_id)) + new > CATEGORY_CHILD_LIMIT:
        raise ApiError(409, "category_full")


def _create(request: Request, ctx: _ScopeCtx) -> Response:
    row, org, guild_id = _writable(request.user, ctx)
    body = parse_body(CreateTeamChannelsRequest, request.data)
    category = row.categories.filter(
        state=DiscordManagedCategory.State.ACTIVE,
        guild_id=guild_id,
        channel_id=body.category_id,
    ).first()
    if category is None:
        raise ApiError(409, "unknown_id")
    job_id = _lock(ctx, org, request.user, "create")
    try:
        _category_room(ctx, category, guild_id, body.create_lobby)
        with transaction.atomic():
            claims = channels_service.claim_team_channels(
                ctx.scope, category, create_lobby=body.create_lobby
            )
    except ApiError as exc:
        _abort(ctx, job_id, exc.code)
        raise
    except Exception:
        _abort(ctx, job_id, "failed")
        raise
    claim_ids = [*claims.claimed]
    if claims.lobby_claim is not None:
        claim_ids.append(claims.lobby_claim)
    try:
        _start(
            ctx,
            job_id,
            create_team_channels,
            [
                job_id,
                ctx.scope[0],
                ctx.scope[1],
                category.channel_id,
                claim_ids,
                body.create_lobby,
            ],
        )
    except ApiError:
        DiscordManagedChannel.objects.filter(
            pk__in=claim_ids, state=RecordState.CREATING, channel_id__isnull=True
        ).delete()
        raise
    log.info(
        "dsm_team_channels_requested",
        job_id=job_id,
        scope=ctx.scope[0],
        scope_id=ctx.scope[1],
        claimed=len(claim_ids),
        **_LOG,
    )
    return Response(JobAccepted(job_id=job_id).model_dump(mode="json"), status=202)


def _remove(request: Request, ctx: _ScopeCtx) -> Response:
    _, org, _ = _writable(request.user, ctx)
    job_id = _lock(ctx, org, request.user, "remove")
    _start(
        ctx,
        job_id,
        remove_team_channels,
        [job_id, ctx.scope[0], ctx.scope[1], False, None],
    )
    log.info(
        "dsm_team_channels_remove_requested",
        job_id=job_id,
        scope=ctx.scope[0],
        scope_id=ctx.scope[1],
        **_LOG,
    )
    return Response(JobAccepted(job_id=job_id).model_dump(mode="json"), status=202)


def _channels(request: Request, kind: ScopeKind, pk: int) -> Response:
    ctx = _resolve(kind, pk)
    if request.method == "POST":
        return _create(request, ctx)
    if request.method == "DELETE":
        return _remove(request, ctx)
    row = _authorize(request.user, ctx)
    return Response(_team_channels(ctx, row).model_dump(mode="json"))


def _move(request: Request, kind: ScopeKind, pk: int) -> Response:
    ctx = _resolve(kind, pk)
    row, org, guild_id = _writable(request.user, ctx)
    body = parse_body(MoveRequest, request.data)
    if body.direction == "to_lobby":
        category_id = channels_service.scope_category_channel_id(ctx.scope)
        category = (
            row.categories.filter(
                state=DiscordManagedCategory.State.ACTIVE,
                guild_id=guild_id,
                channel_id=category_id,
            ).first()
            if category_id
            else None
        )
        if category is None or not category.lobby_channel_id:
            raise ApiError(409, "no_lobby")
    job_kind: jobs.JobKind = (
        "move_to_teams" if body.direction == "to_teams" else "move_to_lobby"
    )
    job_id = _lock(ctx, org, request.user, job_kind)
    _start(
        ctx,
        job_id,
        move_players,
        [job_id, ctx.scope[0], ctx.scope[1], body.direction],
    )
    log.info(
        "dsm_move_requested",
        job_id=job_id,
        scope=ctx.scope[0],
        scope_id=ctx.scope[1],
        direction=body.direction,
        **_LOG,
    )
    return Response(JobAccepted(job_id=job_id).model_dump(mode="json"), status=202)


@api_view(["GET", "POST", "DELETE"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def tournament_discord_channels(request: Request, pk: int) -> Response:
    return _channels(request, "tournament", pk)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def tournament_discord_channels_move(request: Request, pk: int) -> Response:
    return _move(request, "tournament", pk)


@api_view(["GET", "POST", "DELETE"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def event_discord_channels(request: Request, pk: int) -> Response:
    return _channels(request, "event", pk)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def event_discord_channels_move(request: Request, pk: int) -> Response:
    return _move(request, "event", pk)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def discord_job_status(request: Request, job_id: UUID) -> Response:
    entry = jobs.get_job(str(job_id))
    if entry is None:
        return Response({"detail": "Not found."}, status=404)
    user = request.user
    if entry.get("requested_by") != user.pk:
        org = Organization.objects.nocache().filter(pk=entry.get("org_id")).first()
        if org is None or not has_org_staff_access(user, org):
            raise ApiError(403, "not_permitted")
    return Response(job_status(entry).model_dump(mode="json"))
