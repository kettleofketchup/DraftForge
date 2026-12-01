"""Daphne-side job status for team channel and move jobs (Redis cache only)."""

from collections import Counter
from typing import Any, Literal, get_args
from uuid import uuid4

from django.core.cache import cache

from discordbot.models_server_management import DiscordServerManagement
from discordbot.server_management.channels_service import Scope
from discordbot.server_management.constants import scope_job_key
from discordbot.server_management.internal_schemas_channels import JobUpdate
from org.models import OrgLog
from telemetry.logging import get_logger

log = get_logger(__name__)

JobKind = Literal["create", "remove", "move_to_teams", "move_to_lobby"]
JOB_KINDS: tuple[str, ...] = get_args(JobKind)
JOB_TTL_S = 60 * 60
SCOPE_LOCK_TTL_S = 600
TERMINAL_STATES = frozenset({"done", "partial", "failed"})

_ORGLOG_ACTION: dict[str, str] = {
    "create": "discord_team_channels_create",
    "remove": "discord_team_channels_remove",
    "move_to_teams": "discord_move_players",
    "move_to_lobby": "discord_return_lobby",
}
_LOG = {"system": "discord", "subsystem": "server_management"}


def job_key(job_id: str) -> str:
    return f"dsm_job:{job_id}"


def create_job(
    kind: JobKind, org_id: int, user_id: int | None, *, scope: Scope | None = None
) -> str:
    job_id = str(uuid4())
    epoch = (
        DiscordServerManagement.objects.filter(organization_id=org_id)
        .values("pk", "guild_id", "sync_generation")
        .first()
    )
    cache.set(
        job_key(job_id),
        {
            "job_id": job_id,
            "kind": kind,
            "org_id": org_id,
            "management_id": epoch["pk"] if epoch else None,
            "guild_id": epoch["guild_id"] if epoch else None,
            "generation": epoch["sync_generation"] if epoch else None,
            "requested_by": user_id,
            "scope": list(scope) if scope else None,
            "state": "queued",
            "progress": None,
            "total": None,
            "report": [],
            "error": None,
            "logged": False,
        },
        JOB_TTL_S,
    )
    return job_id


def get_job(job_id: str) -> dict[str, Any] | None:
    entry = cache.get(job_key(job_id))
    return entry if isinstance(entry, dict) else None


def acquire_scope_lock(scope: Scope, job_id: str) -> bool:
    return bool(cache.add(scope_job_key(*scope), job_id, SCOPE_LOCK_TTL_S))


def release_scope_lock(scope: Scope, job_id: str) -> None:
    key = scope_job_key(*scope)
    if cache.get(key) == job_id:
        cache.delete(key)


def _counts(report: list[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(str(e.get("outcome")) for e in report if e.get("outcome")))


def _orglog(entry: dict[str, Any]) -> None:
    action = _ORGLOG_ACTION.get(entry["kind"])
    if action is None:
        return
    OrgLog.objects.create(
        organization_id=entry["org_id"],
        actor_id=entry["requested_by"],
        action=action,
        details={
            "job_id": entry["job_id"],
            "scope": entry["scope"],
            "state": entry["state"],
            "error": entry["error"],
            "counts": _counts(entry["report"]),
        },
    )


def update_job(job_id: str, update: JobUpdate) -> bool:
    entry = get_job(job_id)
    if entry is None:
        return False
    entry.update(
        state=update.state,
        progress=update.progress,
        total=update.total,
        error=update.error,
    )
    if update.report or update.state in TERMINAL_STATES:
        entry["report"] = update.report
    if update.state in TERMINAL_STATES and not entry["logged"]:
        _orglog(entry)
        entry["logged"] = True
    cache.set(job_key(job_id), entry, JOB_TTL_S)
    scope = entry.get("scope")
    if update.release_scope and scope:
        release_scope_lock((scope[0], int(scope[1])), job_id)
    log.info(
        "dsm_job_updated",
        job_id=job_id,
        kind=entry["kind"],
        state=update.state,
        release_scope=update.release_scope,
        **_LOG,
    )
    return True


def fail_job(job_id: str, error: str) -> None:
    entry = get_job(job_id)
    if entry is None:
        return
    entry.update(state="failed", error=error, logged=True)
    cache.set(job_key(job_id), entry, JOB_TTL_S)
