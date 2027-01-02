"""Daphne-side team channel lifecycle: claims, plans, record updates, timing."""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from django.apps import apps
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from app.models import CustomUser
from discordbot.models_server_management import (
    LIVE_STATES,
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordServerManagement,
)
from discordbot.server_management.constants import (
    DEFAULT_TEAM_SIZE,
    LEASE_TTL_S,
    MAX_DELETE_ATTEMPTS,
    TEAM_LIMIT_MAX,
    TEAM_LIMIT_MIN,
    cleanup_lease_key,
    org_lease_key,
    scope_job_key,
)
from discordbot.server_management.internal_schemas_channels import (
    ChannelEpoch,
    ChannelPlan,
    ChannelPlanMember,
    ChannelPlanRecord,
    ChannelPlanTeam,
    ClaimResult,
    DueCleanup,
    OccupancyEntry,
    OccupancyReport,
    RecordUpdate,
    RecordUpdateResponse,
    RoleOverwrite,
)
from events.models import Event, EventTeam
from events.permissions import has_event_staff_access
from league.models import League
from league.permissions import has_league_staff_access
from org.models import Organization
from org.permissions import roster_staff_org_ids
from telemetry.logging import get_logger
from tournament.models import Team, Tournament

log = get_logger(__name__)

Scope = tuple[Literal["tournament", "event"], int]

Kind = DiscordManagedChannel.Kind
RecordState = DiscordManagedChannel.State

EVENT_GRACE = timedelta(hours=6)
EVENT_CLOSE_GRACE = timedelta(hours=2)
TOURNAMENT_PAST_GRACE = timedelta(hours=6)
TOURNAMENT_FALLBACK_GRACE = timedelta(hours=24)
OCCUPANCY_TTL_S = 5 * 60
CREATE_ATTEMPTED = "create_attempted"
LOBBY_SUFFIX = " Lobby"
NAME_MAX = 100

_PLAN_HIDDEN_STATES = (RecordState.DELETED,)
_RECORDED_STATES = (
    RecordState.CREATING,
    RecordState.ACTIVE,
    RecordState.PENDING_DELETE,
)
_LOBBY_CLEAR_STATES = (RecordState.DELETED, RecordState.MISSING, RecordState.ABANDONED)
_CLOSED_EVENT_STATES = ("completed", "cancelled")
_LOG = {"system": "discord", "subsystem": "server_management"}


def occupancy_key(channel_id: str) -> str:
    return f"dsm_occupancy:{channel_id}"


def resolve_scope(kind: str, pk: int) -> Scope:
    if kind == "tournament":
        return ("tournament", pk)
    if kind != "event":
        raise ValueError(kind)
    tournament_id = (
        Event.objects.nocache()
        .filter(pk=pk)
        .values_list("tournament_id", flat=True)
        .get()
    )
    return ("tournament", tournament_id) if tournament_id else ("event", pk)


def clamp_team_size(value: int | None) -> int:
    if value is None:
        return DEFAULT_TEAM_SIZE
    return max(TEAM_LIMIT_MIN, min(TEAM_LIMIT_MAX, value))


def scope_owner(scope: Scope) -> Tournament | Event:
    kind, pk = scope
    if kind == "tournament":
        return Tournament.objects.nocache().select_related("league").get(pk=pk)
    return Event.objects.nocache().get(pk=pk)


def team_size(scope: Scope) -> int:
    return clamp_team_size(scope_owner(scope).people_per_team)


@dataclass(frozen=True)
class _TournamentOwner:
    league_id: int | None
    has_direct_org: bool
    org_id: int | None


@dataclass(frozen=True)
class ChannelFlags:
    enabled: bool
    can_manage: bool


def _tournament_owners(tournament_ids: Collection[int]) -> dict[int, _TournamentOwner]:
    """Owning org per tournament, resolved as tournament_organization does."""
    if not tournament_ids:
        return {}
    rows = list(
        Tournament.objects.nocache()
        .filter(pk__in=tournament_ids)
        .values_list(
            "pk",
            "league_id",
            Coalesce("league__organization_id", "organization_id"),
        )
    )
    fallback = [pk for pk, _, direct_org in rows if direct_org is None]
    source: dict[int, int | None] = {}
    if fallback:
        for tournament_id, org_id in (
            Event.objects.nocache()
            .filter(tournament_id__in=fallback)
            .order_by(*Event._meta.ordering)
            .values_list("tournament_id", "organization_id")
        ):
            source.setdefault(tournament_id, org_id)
    return {
        pk: _TournamentOwner(
            league_id=league_id,
            has_direct_org=direct_org is not None,
            org_id=direct_org if direct_org is not None else source.get(pk),
        )
        for pk, league_id, direct_org in rows
    }


def scope_org_id(owner: Tournament | Event) -> int | None:
    if isinstance(owner, Event):
        return owner.organization_id
    found = _tournament_owners([owner.pk]).get(owner.pk)
    return found.org_id if found else None


def scope_filter(scope: Scope) -> Q:
    kind, pk = scope
    return Q(tournament_id=pk) if kind == "tournament" else Q(event_id=pk)


def scope_teams(scope: Scope) -> list[Team] | list[EventTeam]:
    kind, pk = scope
    if kind == "tournament":
        return list(Team.objects.nocache().filter(tournament_id=pk).order_by("pk"))
    return list(EventTeam.objects.nocache().filter(event_id=pk).order_by("pk"))


def compute_delete_after(scope: Scope, now: datetime) -> datetime:
    owner = scope_owner(scope)
    if isinstance(owner, Tournament):
        if owner.state == "past":
            return now + TOURNAMENT_PAST_GRACE
        return max(now, owner.date_played) + TOURNAMENT_FALLBACK_GRACE
    base = (owner.ends_at or owner.scheduled_at) + EVENT_GRACE
    if owner.state in _CLOSED_EVENT_STATES:
        base = min(base, now + EVENT_CLOSE_GRACE)
    return max(base, now + EVENT_CLOSE_GRACE)


def _owner_fields(scope: Scope) -> dict[str, int]:
    kind, pk = scope
    return {"tournament_id": pk} if kind == "tournament" else {"event_id": pk}


def _team_fields(scope: Scope, team: Team | EventTeam) -> dict[str, int]:
    return (
        {"team_id": team.pk} if scope[0] == "tournament" else {"event_team_id": team.pk}
    )


def live_team_ids(scope: Scope) -> set[int]:
    field = "team_id" if scope[0] == "tournament" else "event_team_id"
    return set(
        DiscordManagedChannel.objects.filter(
            scope_filter(scope), kind=Kind.TEAM_VOICE, state__in=LIVE_STATES
        ).values_list(field, flat=True)
    )


def _insert_claim(fields: dict[str, object]) -> DiscordManagedChannel | None:
    try:
        with transaction.atomic():
            return DiscordManagedChannel.objects.create(**fields)
    except IntegrityError:
        return None


def claim_team_channels(
    scope: Scope, category: DiscordManagedCategory, *, create_lobby: bool
) -> ClaimResult:
    now = timezone.now()
    owner = scope_owner(scope)
    size = clamp_team_size(owner.people_per_team)
    delete_after = compute_delete_after(scope, now)
    live = live_team_ids(scope)
    base = {
        "management_id": category.management_id,
        "category": category,
        "guild_id": category.guild_id,
        "parent_id": category.channel_id,
        "state": RecordState.CREATING,
        "claimed_at": now,
        "delete_after": delete_after,
        **_owner_fields(scope),
    }
    result = ClaimResult()
    for team in scope_teams(scope):
        if team.pk in live:
            result.exists.append(team.pk)
            continue
        row = _insert_claim(
            {
                **base,
                **_team_fields(scope, team),
                "kind": Kind.TEAM_VOICE,
                "name": team.name[:NAME_MAX],
                "user_limit": size,
            }
        )
        if row is None:
            result.exists.append(team.pk)
        else:
            result.claimed.append(row.pk)
    DiscordManagedChannel.objects.filter(
        scope_filter(scope), state__in=LIVE_STATES
    ).exclude(pk__in=result.claimed).update(delete_after=delete_after)
    if create_lobby and not category.lobby_channel_id:
        lobby_live = DiscordManagedChannel.objects.filter(
            category=category, kind=Kind.LOBBY_VOICE, state__in=LIVE_STATES
        ).exists()
        if not lobby_live:
            row = _insert_claim(
                {
                    **base,
                    "kind": Kind.LOBBY_VOICE,
                    "name": f"{owner.name[: NAME_MAX - len(LOBBY_SUFFIX)]}"
                    f"{LOBBY_SUFFIX}",
                    "user_limit": 0,
                }
            )
            result.lobby_claim = row.pk if row else None
    log.info(
        "dsm_team_channels_claimed",
        scope=scope[0],
        scope_id=scope[1],
        claimed=len(result.claimed),
        exists=len(result.exists),
        lobby_claim=result.lobby_claim,
        **_LOG,
    )
    return result


def _plan_record(record: DiscordManagedChannel) -> ChannelPlanRecord:
    return ChannelPlanRecord(
        id=record.pk,
        channel_id=record.channel_id,
        kind=record.kind,
        state=record.state,
        name=record.name,
        delete_attempts=record.delete_attempts,
        guild_id=record.guild_id,
        parent_id=record.parent_id,
        team_pk=record.team_id,
        event_team_pk=record.event_team_id,
        user_limit=record.user_limit,
        claimed_at=record.claimed_at,
        creation_started=(record.last_error or {}).get("code") == CREATE_ATTEMPTED,
        delete_intent=(record.last_error or {}).get("delete_intent"),
    )


def members_by_team(
    scope: Scope, teams: list[Team] | list[EventTeam]
) -> dict[int, list[ChannelPlanMember]]:
    model = Team if scope[0] == "tournament" else EventTeam
    owner_field = "team_id" if scope[0] == "tournament" else "eventteam_id"
    team_ids = [t.pk for t in teams]
    user_ids: dict[int, set[int]] = defaultdict(set)
    for team_id, user_id in model.members.through.objects.filter(
        **{f"{owner_field}__in": team_ids}
    ).values_list(owner_field, "customuser_id"):
        user_ids[team_id].add(user_id)
    for team in teams:
        if team.captain_id:
            user_ids[team.pk].add(team.captain_id)
    all_ids = {u for ids in user_ids.values() for u in ids}
    discord_ids = dict(
        CustomUser.objects.nocache()
        .filter(pk__in=all_ids, is_active=True)
        .values_list("pk", "discordId")
    )
    proven = set(
        apps.get_model("social_django", "UserSocialAuth")
        .objects.filter(
            provider="discord",
            user_id__in=discord_ids,
            uid__in=[did for did in discord_ids.values() if did],
        )
        .values_list("user_id", "uid")
    )
    return {
        team_id: [
            ChannelPlanMember(
                user_pk=u,
                discord_id=discord_ids[u] if (u, discord_ids[u]) in proven else None,
            )
            for u in sorted(ids)
            if u in discord_ids
        ]
        for team_id, ids in user_ids.items()
    }


def enabled_management(
    org_id: int | None,
) -> tuple[DiscordServerManagement, str] | None:
    if org_id is None:
        return None
    server_id = (
        Organization.objects.nocache()
        .filter(pk=org_id)
        .values_list("discord_server_id", flat=True)
        .first()
    )
    row = DiscordServerManagement.objects.filter(organization_id=org_id).first()
    if row is None or row.state != DiscordServerManagement.State.ENABLED:
        return None
    if not row.is_verified_fresh(server_id) or not row.guild_id:
        return None
    return row, row.guild_id


def _role_overwrites(
    row: DiscordServerManagement, category: DiscordManagedCategory | None
) -> list[RoleOverwrite]:
    if category is None:
        return []
    mask = int(category.authorized_mask)
    pairs = (
        (row.admin_role_id, row.admin_allow()),
        (row.staff_role_id, row.staff_allow()),
    )
    return [
        RoleOverwrite(role_id=role_id, allow=allow & mask)
        for role_id, allow in pairs
        if role_id and allow & mask
    ]


def channel_plan(scope: Scope, category_channel_id: str | None = None) -> ChannelPlan:
    try:
        owner = scope_owner(scope)
    except (Tournament.DoesNotExist, Event.DoesNotExist):
        return ChannelPlan(available=False)
    bound = enabled_management(scope_org_id(owner))
    if bound is None:
        return ChannelPlan(available=False)
    row, guild_id = bound
    active = list(
        row.categories.filter(
            state=DiscordManagedCategory.State.ACTIVE, guild_id=guild_id
        ).order_by("pk")
    )
    category = next(
        (c for c in active if c.channel_id == category_channel_id),
        None,
    )
    if category_channel_id is not None and category is None:
        return ChannelPlan(available=False)
    records = list(
        DiscordManagedChannel.objects.filter(
            scope_filter(scope), management=row, guild_id=guild_id
        )
        .exclude(state__in=_PLAN_HIDDEN_STATES)
        .order_by("pk")
    )
    teams = scope_teams(scope)
    members = members_by_team(scope, teams)
    size = clamp_team_size(owner.people_per_team)
    record_by_team = {
        (r.team_id or r.event_team_id): r.pk
        for r in records
        if r.kind == Kind.TEAM_VOICE and r.state in LIVE_STATES
    }
    is_tournament = scope[0] == "tournament"
    recorded = DiscordManagedChannel.objects.filter(
        guild_id=guild_id, channel_id__isnull=False
    ).exclude(state__in=(RecordState.DELETED, RecordState.MISSING))
    if category is not None:
        recorded = recorded.filter(parent_id=category.channel_id)
    return ChannelPlan(
        available=True,
        guild_id=guild_id,
        category_id=category.channel_id if category else None,
        lobby_channel_id=category.lobby_channel_id if category else None,
        teams=[
            ChannelPlanTeam(
                team_pk=team.pk if is_tournament else None,
                event_team_pk=None if is_tournament else team.pk,
                record_id=record_by_team.get(team.pk),
                name=team.name,
                size=size,
                members=members.get(team.pk, []),
            )
            for team in teams
        ],
        records=[_plan_record(r) for r in records],
        scope_name=owner.name,
        managed_category_ids=[c.channel_id for c in active],
        excluded_channel_ids=sorted(
            {str(cid) for c in active for cid in c.excluded_channel_ids}
        ),
        approved_private_channel_ids=sorted(
            {str(cid) for c in active for cid in c.approved_private_channel_ids}
        ),
        recorded_channel_ids=sorted(set(recorded.values_list("channel_id", flat=True))),
        role_overwrites=_role_overwrites(row, category),
        epoch=management_epoch(row),
    )


def _apply_update(update: RecordUpdate, now: datetime) -> bool:
    record = (
        DiscordManagedChannel.objects.select_for_update()
        .select_related("category")
        .filter(pk=update.id)
        .first()
    )
    if record is None:
        return False
    if update.state == RecordState.CREATING and record.state != RecordState.CREATING:
        return False
    previous_channel = record.channel_id
    record.state = update.state
    if update.channel_id is not None:
        record.channel_id = update.channel_id
    if update.name is not None:
        record.name = update.name[:NAME_MAX]
    if update.delete_after is not None:
        record.delete_after = update.delete_after
    if update.delete_attempts is not None:
        record.delete_attempts = update.delete_attempts
    if update.last_error is not None:
        record.last_error = update.last_error
    if update.state == RecordState.DELETED and record.deleted_at is None:
        record.deleted_at = now
    try:
        with transaction.atomic():
            record.save()
    except IntegrityError:
        log.warning(
            "dsm_channel_record_rejected",
            record_id=update.id,
            state=update.state,
            channel_id=update.channel_id,
            **_LOG,
        )
        return False
    category = record.category
    if record.kind == Kind.LOBBY_VOICE and category is not None:
        channel_id = record.channel_id or previous_channel
        if record.state == RecordState.ACTIVE and not category.lobby_channel_id:
            category.lobby_channel_id = record.channel_id
            category.save(update_fields=["lobby_channel_id"])
        elif (
            record.state in _LOBBY_CLEAR_STATES
            and channel_id
            and category.lobby_channel_id == channel_id
        ):
            category.lobby_channel_id = None
            category.save(update_fields=["lobby_channel_id"])
    return True


def record_update(updates: list[RecordUpdate]) -> RecordUpdateResponse:
    now = timezone.now()
    response = RecordUpdateResponse()
    with transaction.atomic():
        for update in updates:
            target = (
                response.applied if _apply_update(update, now) else response.rejected
            )
            target.append(update.id)
    log.info(
        "dsm_channel_records_updated",
        applied=len(response.applied),
        rejected=len(response.rejected),
        **_LOG,
    )
    return response


def due_cleanup_records(now: datetime) -> list[DiscordManagedChannel]:
    due = Q(
        state__in=(RecordState.ACTIVE, RecordState.PENDING_DELETE),
        delete_after__lte=now,
        delete_attempts__lt=MAX_DELETE_ATTEMPTS,
    )
    stale_claim = Q(
        state=RecordState.CREATING,
        channel_id__isnull=True,
        claimed_at__lte=now - timedelta(minutes=15),
    )
    return list(
        DiscordManagedChannel.objects.select_related("management")
        .filter(due | stale_claim)
        .exclude(tournament__state="in_progress")
        .order_by("guild_id", "pk")
    )


def _record_scope_key(record: DiscordManagedChannel) -> str | None:
    if record.tournament_id is not None:
        return scope_job_key("tournament", record.tournament_id)
    if record.event_id is not None:
        return scope_job_key("event", record.event_id)
    return None


def _lock_cleanup_scopes(
    records: list[DiscordManagedChannel], lease_id: str
) -> list[DiscordManagedChannel]:
    scope_keys = {k for r in records if (k := _record_scope_key(r)) is not None}
    org_keys = {
        org_lease_key(r.management.organization_id)
        for r in records
        if r.management is not None
    }
    held = {
        k for k in sorted(org_keys | scope_keys) if cache.add(k, lease_id, LEASE_TTL_S)
    }
    cache.set(cleanup_lease_key(lease_id), sorted(held), LEASE_TTL_S)
    return [
        r
        for r in records
        if ((k := _record_scope_key(r)) is None or k in held)
        and (
            r.management is None or org_lease_key(r.management.organization_id) in held
        )
    ]


def _cleanup_members(
    records: list[DiscordManagedChannel],
) -> dict[int, list[ChannelPlanMember]]:
    team_ids = {r.team_id for r in records if r.team_id is not None}
    event_team_ids = {r.event_team_id for r in records if r.event_team_id is not None}
    by_team = members_by_team(
        ("tournament", 0), list(Team.objects.nocache().filter(pk__in=team_ids))
    )
    by_event_team = members_by_team(
        ("event", 0), list(EventTeam.objects.nocache().filter(pk__in=event_team_ids))
    )
    members: dict[int, list[ChannelPlanMember]] = {}
    for r in records:
        if r.kind != Kind.TEAM_VOICE:
            continue
        if r.team_id is not None:
            members[r.pk] = by_team.get(r.team_id, [])
        elif r.event_team_id is not None:
            members[r.pk] = by_event_team.get(r.event_team_id, [])
    return members


def _managed_by_guild(guild_ids: set[str]) -> dict[str, list[str]]:
    managed: dict[str, list[str]] = defaultdict(list)
    for guild_id, channel_id in (
        DiscordManagedCategory.objects.filter(
            guild_id__in=guild_ids, state=DiscordManagedCategory.State.ACTIVE
        )
        .order_by("pk")
        .values_list("guild_id", "channel_id")
    ):
        managed[guild_id].append(channel_id)
    return dict(managed)


def _category_ids_by_guild(guild_ids: set[str], field: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = defaultdict(list)
    for guild_id, ids in DiscordManagedCategory.objects.filter(
        guild_id__in=guild_ids, state=DiscordManagedCategory.State.ACTIVE
    ).values_list("guild_id", field):
        found[guild_id].extend(str(cid) for cid in ids or [])
    return dict(found)


def due_cleanup(now: datetime) -> DueCleanup:
    lease_id = uuid4().hex
    records = _lock_cleanup_scopes(due_cleanup_records(now), lease_id)
    guilds = {r.guild_id for r in records}
    return DueCleanup(
        records=[_plan_record(r) for r in records],
        members=_cleanup_members(records),
        managed_category_ids=_managed_by_guild(guilds),
        excluded_channel_ids=_category_ids_by_guild(guilds, "excluded_channel_ids"),
        approved_private_channel_ids=_category_ids_by_guild(
            guilds, "approved_private_channel_ids"
        ),
        lease_id=lease_id,
        epochs={
            r.pk: epoch
            for r in records
            if r.management is not None
            and (epoch := management_epoch(r.management)) is not None
        },
    )


def release_cleanup(lease_id: str) -> None:
    lease_key = cleanup_lease_key(lease_id)
    keys: list[str] = cache.get(lease_key) or []
    found = cache.get_many(keys)
    cache.delete_many([k for k in keys if found.get(k) == lease_id])
    cache.delete(lease_key)


def store_occupancy(report: OccupancyReport, now: datetime) -> int:
    ids = [c.channel_id for c in report.channels]
    recorded = set(
        DiscordManagedChannel.objects.filter(
            guild_id=report.guild_id,
            channel_id__in=ids,
            state__in=_RECORDED_STATES,
        ).values_list("channel_id", flat=True)
    )
    observed_at = report.observed_at or now
    if not report.available or not now - timedelta(
        minutes=2
    ) <= observed_at <= now + timedelta(seconds=30):
        cache.delete_many([occupancy_key(channel_id) for channel_id in recorded])
        return 0
    stored = 0
    for channel in report.channels:
        if channel.channel_id not in recorded:
            continue
        cache.set(
            occupancy_key(channel.channel_id),
            {
                "member_ids": list(channel.member_ids),
                "observed_at": observed_at.isoformat(),
            },
            OCCUPANCY_TTL_S,
        )
        stored += 1
    return stored


def read_occupancy(channel_ids: list[str]) -> dict[str, OccupancyEntry | None]:
    found = cache.get_many([occupancy_key(c) for c in channel_ids])
    result: dict[str, OccupancyEntry | None] = {}
    for channel_id in channel_ids:
        entry = found.get(occupancy_key(channel_id))
        result[channel_id] = (
            OccupancyEntry(
                member_count=len(entry["member_ids"]),
                observed_at=datetime.fromisoformat(entry["observed_at"]),
            )
            if entry
            else None
        )
    return result


def watched_df_channels() -> list[tuple[str, str]]:
    return sorted(
        DiscordManagedChannel.objects.filter(
            state__in=_RECORDED_STATES, channel_id__isnull=False
        )
        .values_list("guild_id", "channel_id")
        .distinct()
    )


def _reschedulable() -> Q:
    return Q(state__in=LIVE_STATES) | Q(
        state=RecordState.PENDING_DELETE, last_error__delete_intent__isnull=True
    )


def _set_live_delete_after(filter_q: Q, delete_after: datetime) -> int:
    return DiscordManagedChannel.objects.filter(filter_q, _reschedulable()).update(
        delete_after=delete_after
    )


def on_tournament_state_change(tournament_id: int, old: str, new: str) -> None:
    if old == new or not (new == "past" or old == "past"):
        return
    now = timezone.now()
    scope: Scope = ("tournament", tournament_id)
    if new == "past":
        delete_after = now + TOURNAMENT_PAST_GRACE
    else:
        delete_after = compute_delete_after(scope, now)
    count = _set_live_delete_after(Q(tournament_id=tournament_id), delete_after)
    if count:
        log.info(
            "dsm_tournament_cleanup_rescheduled",
            tournament_id=tournament_id,
            old=old,
            new=new,
            count=count,
            **_LOG,
        )


def on_event_timing_change(event_id: int, *, closed: bool) -> None:
    records = DiscordManagedChannel.objects.filter(
        _reschedulable(), event_id=event_id, tournament__isnull=True
    )
    now = timezone.now()
    if closed:
        cap = now + EVENT_CLOSE_GRACE
        count = records.filter(
            Q(delete_after__isnull=True) | Q(delete_after__gt=cap)
        ).update(delete_after=cap)
    elif records.exists():
        count = records.update(
            delete_after=compute_delete_after(("event", event_id), now)
        )
    else:
        count = 0
    if count:
        log.info(
            "dsm_event_cleanup_rescheduled",
            event_id=event_id,
            closed=closed,
            count=count,
            **_LOG,
        )


def tournament_channel_flags(
    user: CustomUser | AnonymousUser,
    tournament_ids: Collection[int],
    *,
    require_enabled: bool = True,
) -> dict[int, ChannelFlags]:
    owners = _tournament_owners(tournament_ids)
    enabled = enabled_org_ids(
        {o.org_id for o in owners.values() if o.org_id is not None}
    )
    wanted = {
        o.org_id
        for o in owners.values()
        if o.org_id is not None and (o.org_id in enabled or not require_enabled)
    }
    roster = roster_staff_org_ids(user, wanted)
    league_edit: dict[int, bool] = {}
    flags: dict[int, ChannelFlags] = {}
    for pk, owner in owners.items():
        on = owner.org_id in enabled
        can = owner.org_id in roster and (on or not require_enabled)
        if can and owner.league_id is not None and not owner.has_direct_org:
            # Roster staff of the owning org already pass can_edit_tournament
            # unless an org-less league leaves the source event's org as owner.
            if owner.league_id not in league_edit:
                league_edit[owner.league_id] = has_league_staff_access(
                    user, League.objects.nocache().get(pk=owner.league_id)
                )
            can = league_edit[owner.league_id]
        flags[pk] = ChannelFlags(enabled=on, can_manage=can)
    return flags


def can_manage_discord_channels(
    user: CustomUser | AnonymousUser,
    scope_obj: Tournament | Event,
    *,
    require_enabled: bool = True,
) -> bool:
    if not user.is_authenticated:
        return False
    if isinstance(scope_obj, Event) and not scope_obj.tournament_id:
        org_id = scope_obj.organization_id
        if require_enabled and org_id not in enabled_org_ids({org_id}):
            return False
        if not roster_staff_org_ids(user, {org_id}):
            return False
        return has_event_staff_access(user, scope_obj)
    tournament_id = (
        scope_obj.tournament_id if isinstance(scope_obj, Event) else scope_obj.pk
    )
    found = tournament_channel_flags(
        user, [tournament_id], require_enabled=require_enabled
    ).get(tournament_id)
    return found is not None and found.can_manage


def enabled_org_ids(org_ids: set[int]) -> set[int]:
    if not org_ids:
        return set()
    return set(
        DiscordServerManagement.objects.filter(
            organization_id__in=org_ids,
            state=DiscordServerManagement.State.ENABLED,
            verified_at__isnull=False,
            guild_id__isnull=False,
            organization__discord_server_id=F("guild_id"),
        ).values_list("organization_id", flat=True)
    )


def scope_category_channel_id(scope: Scope) -> str | None:
    records = list(
        DiscordManagedChannel.objects.filter(
            scope_filter(scope), state=RecordState.ACTIVE
        )
        .order_by("pk")
        .values_list("kind", "parent_id")
    )
    for wanted in (Kind.TEAM_VOICE, Kind.LOBBY_VOICE):
        for kind, parent_id in records:
            if kind == wanted and parent_id:
                return parent_id
    return None


def attach_event_channel_flags(
    items: list[dict[str, Any]],
    events_by_pk: dict[int, Event],
    user: CustomUser | AnonymousUser,
) -> None:
    for payload in items:
        payload["discord_management_enabled"] = False
        payload["can_manage_discord_channels"] = False
    events = events_by_pk.values()
    tournament_flags = tournament_channel_flags(
        user, {ev.tournament_id for ev in events if ev.tournament_id}
    )
    plain_orgs = {ev.organization_id for ev in events if not ev.tournament_id}
    enabled = enabled_org_ids(plain_orgs)
    roster = roster_staff_org_ids(user, plain_orgs & enabled)
    for p in items:
        ev = events_by_pk.get(p["id"])
        if ev is None:
            continue
        if ev.tournament_id:
            flags = tournament_flags.get(ev.tournament_id)
            if flags is not None:
                p["discord_management_enabled"] = flags.enabled
                p["can_manage_discord_channels"] = flags.can_manage
            continue
        if ev.organization_id not in enabled:
            continue
        p["discord_management_enabled"] = True
        p["can_manage_discord_channels"] = (
            p["user_can_manage"] and ev.organization_id in roster
        )


def tournament_channel_flag_payload(
    user: CustomUser | AnonymousUser, tournament_id: int
) -> dict[str, bool]:
    flags = tournament_channel_flags(user, [tournament_id]).get(tournament_id)
    return {
        "discord_management_enabled": bool(flags and flags.enabled),
        "can_manage_discord_channels": bool(flags and flags.can_manage),
    }


def scope_management(scope: Scope) -> DiscordServerManagement | None:
    try:
        owner = scope_owner(scope)
    except (Tournament.DoesNotExist, Event.DoesNotExist):
        return None
    bound = enabled_management(scope_org_id(owner))
    return bound[0] if bound else None


def scope_lease_org_id(scope: Scope) -> int | None:
    try:
        return scope_org_id(scope_owner(scope))
    except (Tournament.DoesNotExist, Event.DoesNotExist):
        return None


def management_epoch(row: DiscordServerManagement) -> ChannelEpoch | None:
    if not row.guild_id:
        return None
    return ChannelEpoch(
        org_id=row.organization_id,
        management_id=row.pk,
        guild_id=row.guild_id,
        generation=row.sync_generation,
    )


def write_allowed(
    epoch: ChannelEpoch, lease_id: str, category_ids: Collection[str]
) -> bool:
    if cache.get(org_lease_key(epoch.org_id)) != lease_id:
        return False
    row = (
        DiscordServerManagement.objects.select_related("organization")
        .filter(pk=epoch.management_id, organization_id=epoch.org_id)
        .first()
    )
    if (
        row is None
        or row.state != DiscordServerManagement.State.ENABLED
        or row.guild_id != epoch.guild_id
        or row.sync_generation != epoch.generation
        or not row.is_verified_fresh(row.organization.discord_server_id)
    ):
        return False
    wanted = set(category_ids)
    return wanted == set(
        row.categories.filter(
            channel_id__in=wanted,
            guild_id=epoch.guild_id,
            state=DiscordManagedCategory.State.ACTIVE,
        ).values_list("channel_id", flat=True)
    )
