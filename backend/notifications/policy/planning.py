"""Plan member messages against policy and preferences, and record their outcomes."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from notifications.models import (
    DeliveryStatus,
    MessageDelivery,
    NotificationPreference,
    OrgNotificationPolicy,
)
from notifications.policy.catalog import PreferenceMap, build_catalog
from notifications.registry import Channel, get_message_type
from telemetry.logging import get_logger

log = get_logger(__name__)

LOG = {"system": "notifications", "subsystem": "policy"}


class PlanOutcome(StrEnum):
    SEND = "send"
    SUPPRESSED_OPT_OUT = "suppressed_opt_out"
    DUPLICATE = "duplicate"
    SKIPPED_NO_DISCORD = "skipped_no_discord"


_ROW_STATUS: dict[PlanOutcome, DeliveryStatus] = {
    PlanOutcome.SEND: DeliveryStatus.PENDING,
    PlanOutcome.SUPPRESSED_OPT_OUT: DeliveryStatus.SUPPRESSED_OPT_OUT,
    PlanOutcome.SKIPPED_NO_DISCORD: DeliveryStatus.SKIPPED_NO_DISCORD,
}


@dataclass(frozen=True, slots=True)
class PlannedDelivery:
    user_id: int
    outcome: PlanOutcome
    delivery_id: int | None
    discord_user_id: str
    # For DUPLICATE: the status of the row that already holds the dedupe key,
    # and what this plan would decide for the member now.
    existing_status: str | None = None
    decision: PlanOutcome | None = None


@dataclass(frozen=True, slots=True)
class DeliveryPlan:
    message_key: str
    items: tuple[PlannedDelivery, ...]
    essential: bool = False
    dm_fallback_ephemeral: bool = True

    @property
    def to_send(self) -> tuple[PlannedDelivery, ...]:
        return tuple(i for i in self.items if i.outcome == PlanOutcome.SEND)

    def counts(self) -> dict[str, int]:
        counts = {o.value: 0 for o in PlanOutcome}
        for item in self.items:
            counts[item.outcome.value] += 1
        return counts


def _existing_dedupe(keys: list[str]) -> dict[str, tuple[int, str]]:
    if not keys:
        return {}
    return {
        key: (pk, status)
        for key, pk, status in MessageDelivery.objects.filter(
            dedupe_key__in=keys
        ).values_list("dedupe_key", "pk", "status")
    }


def _preferences(user_ids: list[int], org_id: int | None) -> dict[int, PreferenceMap]:
    org_q = Q(organization__isnull=True)
    if org_id is not None:
        org_q |= Q(organization_id=org_id)
    prefs: dict[int, dict[tuple[int | None, str], bool]] = {}
    rows = (
        NotificationPreference.objects.nocache()
        .filter(org_q, user_id__in=user_ids)
        .values_list("user_id", "organization_id", "scope", "opted_out")
    )
    for user_id, owner, scope, opted_out in rows:
        prefs.setdefault(user_id, {})[(owner, scope)] = opted_out
    return prefs


def _unique(user_ids: Iterable[int]) -> list[int]:
    return list(dict.fromkeys(user_ids))


def plan_deliveries(
    message_key: str,
    user_ids: Sequence[int],
    *,
    organization_id: int | None,
    event_id: int | None = None,
    tournament_id: int | None = None,
    channel: Channel = Channel.DM,
    dedupe_scope: str | None = None,
) -> DeliveryPlan:
    """Decide, per recipient, whether to send; write one MessageDelivery per decision.

    Queries do not grow with the recipient count (apart from the backend's
    insert batching). Reads bypass cacheops so policy changes apply at once.
    """
    try:
        message = get_message_type(message_key)
    except KeyError:
        raise ValueError(f"unknown message key {message_key!r}") from None
    channel = Channel(channel)
    if channel not in message.channels:
        raise ValueError(f"{message_key} is not sent on channel {channel.value!r}")

    requested = _unique(user_ids)
    discord_ids: dict[int, str] = {
        pk: discord_id or ""
        for pk, discord_id in get_user_model()
        .objects.nocache()
        .filter(pk__in=requested)
        .values_list("pk", "discordId")
    }
    recipients = [pk for pk in requested if pk in discord_ids]
    if len(recipients) != len(requested):
        log.warning(
            "plan_unknown_recipients",
            **LOG,
            message_key=message_key,
            unknown=len(requested) - len(recipients),
        )

    policy = (
        OrgNotificationPolicy.objects.nocache()
        .filter(organization_id=organization_id)
        .first()
        if organization_id is not None
        else None
    )
    catalog = build_catalog(policy)
    effective = catalog.type(message_key)
    prefs = _preferences(recipients, organization_id)
    dedupe = {
        pk: f"{dedupe_scope}:{pk}" if dedupe_scope is not None else None
        for pk in recipients
    }

    def decide(pk: int) -> PlanOutcome:
        if catalog.is_suppressed(message_key, prefs.get(pk, {}), organization_id):
            return PlanOutcome.SUPPRESSED_OPT_OUT
        if channel == Channel.DM and not discord_ids[pk]:
            return PlanOutcome.SKIPPED_NO_DISCORD
        return PlanOutcome.SEND

    decisions = {pk: decide(pk) for pk in recipients}

    def attempt() -> tuple[PlannedDelivery, ...]:
        existing = _existing_dedupe([k for k in dedupe.values() if k is not None])
        new_rows: list[tuple[int, MessageDelivery]] = []
        for pk in recipients:
            key = dedupe[pk]
            if key is not None and key in existing:
                continue
            row = MessageDelivery(
                message_key=message_key,
                group_key=effective.group,
                essential=effective.essential,
                channel=channel.value,
                status=_ROW_STATUS[decisions[pk]],
                # Only a send holds the key, so a later plan can still reach a
                # member who was opted out or unlinked this time.
                dedupe_key=key if decisions[pk] == PlanOutcome.SEND else None,
                recipient_id=pk,
                discord_user_id=discord_ids[pk],
                organization_id=organization_id,
                event_id=event_id,
                tournament_id=tournament_id,
            )
            row.fill_refs()
            new_rows.append((pk, row))
        with transaction.atomic():
            MessageDelivery.objects.bulk_create([row for _, row in new_rows])
        created = {pk: row.pk for pk, row in new_rows}
        items: list[PlannedDelivery] = []
        for pk in recipients:
            key = dedupe[pk]
            if pk in created:
                items.append(
                    PlannedDelivery(pk, decisions[pk], created[pk], discord_ids[pk])
                )
            else:
                assert key is not None
                existing_pk, status = existing[key]
                items.append(
                    PlannedDelivery(
                        pk,
                        PlanOutcome.DUPLICATE,
                        existing_pk,
                        discord_ids[pk],
                        status,
                        decisions[pk],
                    )
                )
        return tuple(items)

    with transaction.atomic():
        try:
            items = attempt()
        except IntegrityError:
            if dedupe_scope is None:
                raise
            # A concurrent planner took a dedupe key between lookup and insert.
            items = attempt()

    plan = DeliveryPlan(
        message_key=message_key,
        items=items,
        essential=effective.essential,
        dm_fallback_ephemeral=catalog.dm_fallback_ephemeral,
    )
    log.info(
        "deliveries_planned",
        **LOG,
        message_key=message_key,
        org_id=organization_id,
        event_id=event_id,
        tournament_id=tournament_id,
        channel=channel.value,
        **plan.counts(),
    )
    return plan


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    delivery_id: int
    status: str
    error_code: int | None = None
    http_status: int | None = None
    # The discordbot.DiscordDM ledger row that carried the send, if any.
    dm_id: int | None = None


@dataclass(frozen=True, slots=True)
class RecordSummary:
    updated: int
    ignored: int


_SEND_OUTCOMES: frozenset[str] = frozenset(
    {
        DeliveryStatus.SENT,
        DeliveryStatus.FAILED,
        DeliveryStatus.SKIPPED_TEST,
        DeliveryStatus.UNKNOWN,
        DeliveryStatus.EPHEMERAL_FALLBACK,
    }
)
# A member who opted out or unlinked Discord before an unconfirmed send was retried.
_PLAN_SKIPS: frozenset[str] = frozenset(
    {DeliveryStatus.SUPPRESSED_OPT_OUT, DeliveryStatus.SKIPPED_NO_DISCORD}
)
_TRANSITIONS: dict[str, frozenset[str]] = {
    DeliveryStatus.PENDING: _SEND_OUTCOMES | _PLAN_SKIPS,
    # A resend of a retryable failure, or #512's ephemeral fallback.
    DeliveryStatus.FAILED: _SEND_OUTCOMES | _PLAN_SKIPS,
    DeliveryStatus.SUPPRESSED_OPT_OUT: frozenset({DeliveryStatus.EPHEMERAL_OPTED_OUT}),
}
_DELIVERED: frozenset[str] = frozenset(
    {
        DeliveryStatus.SENT,
        DeliveryStatus.EPHEMERAL_FALLBACK,
        DeliveryStatus.EPHEMERAL_OPTED_OUT,
    }
)
_RESULT_FIELDS = [
    "status",
    "dedupe_key",
    "error_code",
    "http_status",
    "dm",
    "sent_at",
    "updated_at",
]


@dataclass(slots=True)
class _LedgerRow:
    owner: int | None
    error_code: int | None
    http_status: int | None


def _ledger_rows(results: list[DeliveryResult]) -> dict[int, _LedgerRow]:
    """Existing ledger rows named by the results, with the delivery already linked."""
    dm_ids = {r.dm_id for r in results if r.dm_id is not None}
    if not dm_ids:
        return {}
    ledger = MessageDelivery._meta.get_field("dm").related_model
    rows = {
        pk: _LedgerRow(None, code, http)
        for pk, code, http in ledger.objects.filter(pk__in=dm_ids).values_list(
            "pk", "error_code", "http_status"
        )
    }
    for pk, dm_id in MessageDelivery.objects.filter(dm_id__in=dm_ids).values_list(
        "pk", "dm_id"
    ):
        rows[dm_id].owner = pk
    return rows


def record_results(results: Iterable[DeliveryResult]) -> RecordSummary:
    """Apply send outcomes to planned rows. Invalid transitions are logged and skipped.

    A ledger row links to one delivery only; a missing or taken dm_id is not
    linked. A failure without an error code takes the linked ledger row's code.
    """
    results = list(results)
    if not results:
        return RecordSummary(updated=0, ignored=0)
    now: datetime = timezone.now()
    ignored = 0
    with transaction.atomic():
        rows = MessageDelivery.objects.select_for_update().in_bulk(
            {r.delivery_id for r in results}
        )
        ledger = _ledger_rows(results)
        changed: dict[int, MessageDelivery] = {}
        for result in results:
            row = rows.get(result.delivery_id)
            status = str(result.status)
            if row is None or status not in _TRANSITIONS.get(row.status, frozenset()):
                ignored += 1
                log.warning(
                    "delivery_result_ignored",
                    **LOG,
                    delivery_id=result.delivery_id,
                    status=status,
                    current=row.status if row else None,
                )
                continue
            row.status = status
            if status in _PLAN_SKIPS:
                # Like a planned skip: free the key so a later plan can send,
                # and keep any error an earlier attempt stored.
                row.dedupe_key = None
            else:
                row.error_code = result.error_code
                row.http_status = result.http_status
            dm = ledger.get(result.dm_id) if result.dm_id is not None else None
            if dm is not None and dm.owner in (None, row.pk):
                row.dm_id = result.dm_id
                dm.owner = row.pk
                if status == DeliveryStatus.FAILED and result.error_code is None:
                    row.error_code = dm.error_code
                    row.http_status = result.http_status or dm.http_status
            elif result.dm_id is not None:
                log.warning(
                    "delivery_dm_link_skipped",
                    **LOG,
                    delivery_id=row.pk,
                    dm_id=result.dm_id,
                    linked_to=dm.owner if dm else None,
                )
            row.sent_at = now if status in _DELIVERED else None
            row.updated_at = now
            changed[row.pk] = row
        if changed:
            MessageDelivery.objects.bulk_update(list(changed.values()), _RESULT_FIELDS)
    return RecordSummary(updated=len(changed), ignored=ignored)


@dataclass(frozen=True, slots=True)
class UndeliverableMember:
    user_id: int
    delivery_id: int
    message_key: str
    status: str
    error_code: int | None
    created_at: datetime


_ATTEMPTED: tuple[str, ...] = (
    DeliveryStatus.SENT,
    DeliveryStatus.FAILED,
    DeliveryStatus.EPHEMERAL_FALLBACK,
    DeliveryStatus.SKIPPED_NO_DISCORD,
)


def undeliverable_members(event_id: int) -> list[UndeliverableMember]:
    """Members whose latest attempted DM for the event did not arrive."""
    rows = (
        MessageDelivery.objects.filter(
            event_ref=event_id,
            channel=Channel.DM.value,
            status__in=_ATTEMPTED,
            recipient_ref__isnull=False,
        )
        .order_by("recipient_ref", "-created_at", "-id")
        .values_list(
            "recipient_ref", "pk", "message_key", "status", "error_code", "created_at"
        )
    )
    latest: dict[int, UndeliverableMember] = {}
    for user_id, pk, key, status, error_code, created_at in rows:
        if user_id in latest:
            continue
        latest[user_id] = UndeliverableMember(
            user_id, pk, key, status, error_code, created_at
        )
    return [m for m in latest.values() if m.status != DeliveryStatus.SENT]
