"""Celery task that moves team members between team voice channels and the lobby.

Celery-safe: no model imports. The plan comes from the internal API; every
Discord call goes through ``discord_api``.
"""

from collections.abc import Callable
from typing import Any, Literal

from celery import shared_task

from discordbot.internal_client import team_channels as internal_client
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.server_management import discord_api, reconcile, reconcile_channels
from discordbot.server_management.channel_tasks import (
    BotRead,
    post_job_update,
    read_bot,
    write_allowed,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    JobState,
    JobUpdate,
)
from discordbot.server_management.ports_channels import DiscordApi, TeamChannelsClient
from discordbot.server_management.schemas_channels import MoveOutcome, MoveOutcomeValue
from telemetry.logging import get_logger
from user.tasks.avatar_refresh import _is_test_environment

log = get_logger(__name__)

Direction = Literal["to_teams", "to_lobby"]
Scope = tuple[Literal["tournament", "event"], int]
type Channel = dict[str, Any]

SOURCE_BITS = BIT[F.VIEW_CHANNEL] | BIT[F.MOVE_MEMBERS]
TARGET_BITS = BIT[F.VIEW_CHANNEL] | BIT[F.CONNECT] | BIT[F.MOVE_MEMBERS]
_BOT_GONE = frozenset({DiscordWriteError.bot_missing, DiscordWriteError.missing_access})
_REASON = {"to_teams": "move to team channel", "to_lobby": "return to lobby"}
_LOG = {"system": "discord", "subsystem": "server_management"}


class BotMissing(Exception):
    pass


def _category_id(plan: ChannelPlan) -> str | None:
    for kind in ("team_voice", "lobby_voice"):
        for record in plan.records:
            if record.kind == kind and record.state == "active" and record.parent_id:
                return record.parent_id
    return None


def _team_targets(plan: ChannelPlan) -> dict[int, str]:
    by_id = {r.id: r for r in plan.records}
    targets: dict[int, str] = {}
    for index, team in enumerate(plan.teams):
        record = by_id.get(team.record_id) if team.record_id is not None else None
        if record is not None and record.state == "active" and record.channel_id:
            targets[index] = record.channel_id
    return targets


def _missing_bits(bot: BotRead, channel: Channel, needed: int) -> list[str]:
    ctx = bot.bot_ctx
    if ctx.is_owner or ctx.is_admin:
        return []
    held = reconcile.bot_channel_bits(ctx, channel)
    return [flag.value for flag in F if needed & BIT[flag] & ~held]


def _cannot_move(channel: Channel, missing: list[str]) -> str:
    return f"{channel.get('name') or channel['id']}: {', '.join(missing)}"


def _move_one(
    api: DiscordApi,
    g: str,
    discord_id: str,
    target_id: str | None,
    direction: Direction,
    bot: BotRead,
    channels: dict[str, Channel],
    managed: set[str],
    excluded: set[str],
    expected_parent: str | None,
    approved: set[str],
    allowed: Callable[[list[str]], bool],
) -> tuple[MoveOutcomeValue, str | None]:
    state = api.get_voice_state(g, discord_id)
    if isinstance(state, Err):
        if state.code in _BOT_GONE:
            raise BotMissing
        if state.code in (DiscordWriteError.not_in_voice, DiscordWriteError.not_found):
            return "not_in_voice", None
        if state.code is DiscordWriteError.not_in_guild:
            return "not_in_guild", None
        return "failed", state.code.value
    current = str(state.value.get("channel_id") or "")
    if not current:
        return "not_in_voice", None
    if target_id is None:
        return ("no_team_channel" if direction == "to_teams" else "no_lobby"), None
    for cid in {current, target_id}:
        live = api.get_channel(cid)
        if isinstance(live, Err):
            if live.code in _BOT_GONE:
                raise BotMissing
            if live.code is not DiscordWriteError.not_found:
                return "failed", live.code.value
            channels.pop(cid, None)
        elif str(live.value.get("id")) != cid:
            return "outside_category", None
        else:
            channels[cid] = live.value
    source = channels.get(current)
    if not reconcile_channels.authorized_voice_channel(
        source, g, managed, excluded, approved=approved
    ):
        return "outside_category", None
    target = channels.get(target_id)
    if target is None:
        return ("no_team_channel" if direction == "to_teams" else "no_lobby"), None
    if not reconcile_channels.authorized_voice_channel(
        target, g, managed, excluded, expected_parent, approved=approved
    ):
        return "outside_category", None
    if current == target_id:
        return "moved", None
    for channel, needed in ((source, SOURCE_BITS), (target, TARGET_BITS)):
        missing = _missing_bits(bot, channel, needed)
        if missing:
            return "bot_cannot_move_here", _cannot_move(channel, missing)
    parents = [str(source.get("parent_id") or ""), str(target.get("parent_id") or "")]
    if not allowed(sorted(set(parents))):
        return "failed", "authority_changed"
    moved = api.move_member(g, discord_id, target_id, _REASON[direction])
    if isinstance(moved, Err):
        if moved.code in _BOT_GONE:
            raise BotMissing
        if moved.code is DiscordWriteError.missing_permissions:
            return "bot_cannot_move_here", _cannot_move(target, ["MOVE_MEMBERS"])
        if moved.code is DiscordWriteError.not_in_voice:
            return "not_in_voice", None
        return "failed", moved.code.value
    if direction == "to_lobby":
        if not allowed(sorted(set(parents))):
            return "moved", "unmute_failed"
        cleared = api.clear_server_mute(g, discord_id, "returned to lobby")
        if isinstance(cleared, Err):
            return "moved", "unmute_failed"
    return "moved", None


def _finish(
    client: TeamChannelsClient,
    job_id: str,
    outcomes: list[MoveOutcome],
    error: str | None = None,
) -> list[MoveOutcome]:
    moved = sum(1 for o in outcomes if o.outcome == "moved")
    failed = sum(1 for o in outcomes if o.outcome == "failed")
    state: JobState
    if error is not None:
        state = "failed"
    elif failed:
        state = "partial" if moved else "failed"
    else:
        state = "done"
    post_job_update(
        client,
        job_id,
        JobUpdate(
            state=state,
            progress=len(outcomes),
            total=len(outcomes),
            report=[o.model_dump(mode="json") for o in outcomes],
            error=error,
            release_scope=True,
        ),
    )
    return outcomes


def run_move(
    job_id: str,
    scope: Scope,
    direction: Direction,
    *,
    client: TeamChannelsClient = internal_client,
    api: DiscordApi = discord_api,
) -> list[MoveOutcome]:
    outcomes: list[MoveOutcome] = []
    lease = client.acquire_scope_lease(*scope)
    if lease is None or not lease.acquired or lease.lease_id is None:
        return _finish(client, job_id, [], "sync_in_progress")
    try:
        return _run_move(
            job_id, scope, direction, outcomes, client, api, lease.lease_id
        )
    except Exception:
        log.exception(
            "dsm_move_failed",
            job_id=job_id,
            scope=scope[0],
            scope_id=scope[1],
            direction=direction,
            **_LOG,
        )
        _finish(client, job_id, outcomes, "failed")
        raise
    finally:
        client.release_scope_lease(*scope, lease.lease_id)


def _run_move(
    job_id: str,
    scope: Scope,
    direction: Direction,
    outcomes: list[MoveOutcome],
    client: TeamChannelsClient,
    api: DiscordApi,
    lease_id: str,
) -> list[MoveOutcome]:
    post_job_update(client, job_id, JobUpdate(state="running"))
    scope_kind, scope_id = scope
    plan = client.fetch_channel_plan(scope_kind, scope_id, job_id=job_id)
    if not plan.available or not plan.guild_id:
        return _finish(client, job_id, [], "plan_unavailable")
    g = plan.guild_id
    category_id = _category_id(plan)
    lobby_id: str | None = None
    if direction == "to_lobby" and category_id is not None:
        lobby_plan = client.fetch_channel_plan(
            scope_kind, scope_id, category_id, job_id=job_id
        )
        if lobby_plan.available and lobby_plan.guild_id == g:
            lobby_id = lobby_plan.lobby_channel_id
    bot = read_bot(api, g)
    if isinstance(bot, str):
        return _finish(client, job_id, [], bot)
    channels = {str(c["id"]): c for c in bot.channels}
    managed = set(plan.managed_category_ids)
    excluded = set(plan.excluded_channel_ids)
    parents = {r.channel_id: r.parent_id for r in plan.records if r.channel_id}
    team_targets = _team_targets(plan)
    seen: set[int] = set()
    try:
        for index, team in enumerate(plan.teams):
            target_id = team_targets.get(index) if direction == "to_teams" else lobby_id
            for member in team.members:
                if member.user_pk in seen:
                    continue
                seen.add(member.user_pk)
                if not member.discord_id:
                    outcomes.append(
                        MoveOutcome(user_pk=member.user_pk, outcome="no_discord")
                    )
                    continue
                outcome, detail = _move_one(
                    api,
                    g,
                    member.discord_id,
                    target_id,
                    direction,
                    bot,
                    channels,
                    managed,
                    excluded,
                    parents.get(target_id) if direction == "to_teams" else category_id,
                    set(plan.approved_private_channel_ids),
                    lambda ids: write_allowed(client, plan.epoch, lease_id, ids),
                )
                outcomes.append(
                    MoveOutcome(user_pk=member.user_pk, outcome=outcome, detail=detail)
                )
    except BotMissing:
        return _finish(client, job_id, outcomes, "bot_missing")
    log.info(
        "dsm_players_moved",
        job_id=job_id,
        scope=scope_kind,
        scope_id=scope_id,
        direction=direction,
        moved=sum(1 for o in outcomes if o.outcome == "moved"),
        skipped=sum(1 for o in outcomes if o.outcome != "moved"),
        **_LOG,
    )
    return _finish(client, job_id, outcomes)


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def move_players(
    job_id: str, scope_kind: str, scope_id: int, direction: Direction
) -> None:
    if _is_test_environment():
        return
    scope: Scope
    if scope_kind == "tournament":
        scope = ("tournament", scope_id)
    elif scope_kind == "event":
        scope = ("event", scope_id)
    else:
        raise ValueError(scope_kind)
    run_move(job_id, scope, direction)
