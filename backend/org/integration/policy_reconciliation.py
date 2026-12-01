"""Operator-only historical reconciliation of an org's promotion credit mode.

``plan_credit_mode_change`` reads an in-memory snapshot (no writes) and
predicts the settlement every stored receipt gets under the desired mode.
Its SHA-256 digest covers the expected policy, the snapshot fingerprint and
the predicted counts. ``apply_credit_mode_change`` takes the org lock, then
every affected event lock in ascending order, recomputes the plan and only
proceeds when the digest still matches. In one transaction it then voids
every live credit, switches receipt modes, policy revision and the adopted
binding, settles receipts in source order, releases mapped guards (restoring
local points) and audits it all with the operator. The actual ledger and
status counts must equal the plan, or everything rolls back.

A requested mode equal to the current one is a no-op: nothing is written.
More than ``MAX_RECEIPTS`` receipts or ``MAX_EVENTS`` affected events fail
``reconciliation_too_large`` before any write; there is no batching.
Quarantined identities are never relinked and earn no new award.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any, Final
from zoneinfo import ZoneInfo

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Max, Q, QuerySet

from app.models import CustomUser
from events.models import Event
from org.api_connections.promotion_config import resolve_promotion_config
from org.contributions.kinds import ContributionKind
from org.integration import points
from org.integration.event_deletion import lock_organization
from org.integration.event_lock import lock_event
from org.models import (
    ContributionEntry,
    ContributionPointValue,
    Organization,
    OrgApiPromotionAdoption,
    OrgApiPromotionBinding,
    OrgLog,
    OrgUser,
    PromoSend,
)
from org.models_promotion_policy import CreditMode, PromotionCreditPolicy
from org.models_promotion_sync import (
    HOLDING_STATUSES,
    AssociationState,
    ExternalPromotionReceipt,
    OutboxState,
    PointStatus,
    PromotionContactOutbox,
    PromotionSendExternalKey,
)
from org.standing import ledger
from org.standing.periods import resolve_org_tz
from telemetry.logging import get_logger

log = get_logger(__name__)

__all__ = [
    "MAX_EVENTS",
    "MAX_RECEIPTS",
    "CreditModePlan",
    "ReconciliationError",
    "apply_credit_mode_change",
    "plan_credit_mode_change",
]

# A 5,000-receipt apply measured ~32 s on SQLite, past the 30 s busy timeout
# other writers wait; 1,000 keeps the org's write lock to a few seconds.
MAX_RECEIPTS: Final[int] = 1000
MAX_EVENTS: Final[int] = 500
MAX_OPERATOR_LENGTH: Final[int] = 120
PROMO: Final[str] = ContributionKind.PROMO_MESSAGE.value
VOID: Final[str] = ContributionKind.PROMO_VOID.value
RESTORE: Final[str] = ContributionKind.PROMO_RESTORE.value

Row = dict[str, Any]


class ReconciliationError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class CreditModePlan:
    org_id: int
    expected_mode: str
    expected_revision: int
    desired_mode: str
    receipt_state_fingerprint: str
    counts: Mapping[str, int]
    affected_months: tuple[str, ...]
    event_ids: tuple[int, ...]
    config_mode: str | None
    digest: str

    @property
    def config_aligned(self) -> bool:
        return self.config_mode == self.desired_mode

    def report(self) -> dict[str, Any]:
        return {
            "organization": self.org_id,
            "expected_mode": self.expected_mode,
            "expected_revision": self.expected_revision,
            "desired_mode": self.desired_mode,
            "receipt_state_fingerprint": self.receipt_state_fingerprint,
            "counts": dict(self.counts),
            "affected_months": list(self.affected_months),
            "affected_events": len(self.event_ids),
            "config_mode": self.config_mode,
            "config_aligned": self.config_aligned,
            "digest": self.digest,
        }


@dataclass(frozen=True)
class _Snapshot:
    receipts: list[ExternalPromotionReceipt]
    event_ids: tuple[int, ...]
    sends: list[Row]
    entries: list[Row]
    users: list[Row]
    member_ids: frozenset[int]
    echo_ids: frozenset[int]
    links: list[Row]
    config_mode: str | None
    fingerprint: str


def _hash(value: Any) -> str:
    encoded = json.dumps(
        value, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def _rows(query: QuerySet[Any]) -> list[Row]:
    return list(query.order_by("pk").values())


def _month(moment: datetime, zone: ZoneInfo) -> str:
    return moment.astimezone(zone).strftime("%Y-%m")


def _scope(org_id: int) -> tuple[list[ExternalPromotionReceipt], tuple[int, ...]]:
    """The org's receipts and the events they and their credits reach."""
    stored = ExternalPromotionReceipt.objects.filter(organization_id=org_id)
    if stored.count() > MAX_RECEIPTS:
        raise ReconciliationError("reconciliation_too_large")
    receipts = list(stored.order_by("source_contact_id", "pk"))
    event_ids = {r.event_id for r in receipts if r.event_id is not None}
    event_ids.update(
        ContributionEntry.objects.nocache()
        .filter(external_contact__organization_id=org_id)
        .exclude(event_id=None)
        .values_list("event_id", flat=True)
    )
    if len(event_ids) > MAX_EVENTS:
        raise ReconciliationError("reconciliation_too_large")
    return receipts, tuple(sorted(event_ids))


def _snapshot(org: Organization, policy: PromotionCreditPolicy | None) -> _Snapshot:
    receipts, event_ids = _scope(org.pk)
    receipt_ids = [r.pk for r in receipts]
    sends = _rows(PromoSend.objects.filter(event_id__in=event_ids))
    entries = _rows(
        ContributionEntry.objects.nocache().filter(
            Q(external_contact_id__in=receipt_ids)
            | Q(event_id__in=event_ids, kind__in=(PROMO, VOID, RESTORE))
        )
    )
    discord_ids = {d for r in receipts for d in (r.discord_id, r.promoter_discord_id)}
    discord_ids.discard("")
    users = list(
        CustomUser.objects.nocache()
        .filter(
            Q(discordId__in=discord_ids) | Q(pk__in={s["recipient_id"] for s in sends})
        )
        .order_by("pk")
        .values("id", "discordId")
    )
    members = _rows(OrgUser.objects.nocache().filter(organization=org))
    outbox = _rows(PromotionContactOutbox.objects.filter(organization=org))
    links = _rows(
        PromotionSendExternalKey.objects.filter(send_id__in=[s["id"] for s in sends])
    )
    config = resolve_promotion_config(org.pk)
    config_mode = config.binding.credit_mode if config.binding else None
    evidence = {
        "receipts": _rows(ExternalPromotionReceipt.objects.filter(pk__in=receipt_ids)),
        "policy": (
            None if policy is None else [policy.pk, policy.credit_mode, policy.revision]
        ),
        "users": users,
        "members": members,
        "outbox": outbox,
        "sends": sends,
        "entries": entries,
        "links": links,
        "events": _rows(Event.objects.nocache().filter(pk__in=event_ids)),
        "point_values": _rows(
            ContributionPointValue.objects.filter(organization=org, kind=PROMO)
        ),
        "points": ledger.points_for(org, PROMO),
        "timezone": org.timezone,
        "config": [
            config.source,
            config.connection_id,
            config_mode,
            sorted(config.events.items()),
        ],
    }
    return _Snapshot(
        receipts=receipts,
        event_ids=event_ids,
        sends=sends,
        entries=entries,
        users=users,
        member_ids=frozenset(m["user_id"] for m in members),
        echo_ids=frozenset(
            o["applied_contact_log_id"]
            for o in outbox
            if o["state"] == OutboxState.APPLIED
            and o["applied_contact_log_id"] is not None
        ),
        links=links,
        config_mode=config_mode,
        fingerprint=_hash(evidence),
    )


def _eligible(receipt: ExternalPromotionReceipt, mode: str) -> bool:
    if mode == CreditMode.ORGANIZATION:
        return receipt.contact_reason in points.ORGANIZATION_REASONS
    return points.invitation_key(receipt) is not None


def _settled(snap: _Snapshot, mode: str) -> dict[int, str]:
    """Each receipt's status after resettling in source order (``points.settle``)."""
    user_by_discord: dict[str, int] = {}
    for user in snap.users:
        user_by_discord.setdefault(user["discordId"] or "", user["id"])
    held: set[points.InvitationKey] = set()
    result: dict[int, str] = {}
    for receipt in snap.receipts:
        key = points.invitation_key(receipt)
        promoter = receipt.promoter_discord_id
        if receipt.retracted_at is not None:
            status = PointStatus.RETRACTED
        elif receipt.association_state == AssociationState.QUARANTINED:
            status = PointStatus.NOT_APPLICABLE
        elif not _eligible(receipt, mode):
            status = PointStatus.NOT_APPLICABLE
        elif receipt.source_contact_id in snap.echo_ids:
            status = PointStatus.ECHO
        elif key is not None and key in held:
            status = PointStatus.DUPLICATE
        else:
            if key is not None:
                held.add(key)
            credited = (
                promoter
                and promoter != receipt.discord_id
                and user_by_discord.get(promoter) in snap.member_ids
            )
            status = PointStatus.CREDITED if credited else PointStatus.UNCREDITED
        result[receipt.pk] = status
    return result


def _send_discord(send: Row, current: Mapping[int, str]) -> str:
    return send["recipient_discord_id"] or current.get(send["recipient_id"], "")


def _local_changes(
    snap: _Snapshot, org_id: int, settled: Mapping[int, str], zone: ZoneInfo
) -> tuple[int, int, set[str]]:
    """Local points voided (``void_local``) and restored (``_restore_local``)."""
    held = {
        key
        for r in snap.receipts
        if settled[r.pk] in HOLDING_STATUSES
        and (key := points.invitation_key(r)) is not None
    }
    released = {
        key for r in snap.receipts if (key := points.invitation_key(r)) is not None
    } - held
    current = {u["id"]: u["discordId"] or "" for u in snap.users}
    original = {e["promo_send_id"]: e for e in snap.entries if e["promo_send_id"]}
    voided_keys: dict[int, set[str]] = {}
    for entry in snap.entries:
        if entry["kind"] == VOID and entry["external_point_discord_id"]:
            voided_keys.setdefault(entry["reversal_of_id"], set()).add(
                entry["external_point_discord_id"]
            )
    linked: dict[int, set[str]] = {}
    for link in snap.links:
        linked.setdefault(link["send_id"], set()).add(link["discord_id"])
    earns = {s["id"]: s["earns_points"] for s in snap.sends}
    voided = {e["id"]: e["voided"] for e in snap.entries}
    months: set[str] = set()
    void_count = 0
    for send in snap.sends:
        key = (org_id, send["event_id"], _send_discord(send, current))
        if key not in held or not earns[send["id"]]:
            continue
        earns[send["id"]] = False
        entry = original.get(send["id"])
        if entry is not None and not voided[entry["id"]]:
            voided[entry["id"]] = True
            void_count += 1
            months.add(_month(entry["occurred_at"], zone))

    def aliases(send: Row, *, guard: bool) -> set[str]:
        names = {send["recipient_discord_id"]} if guard else set()
        names.add(_send_discord(send, current))
        names |= linked.get(send["id"], set())
        entry = original.get(send["id"])
        if entry is not None and (not guard or voided[entry["id"]]):
            names |= voided_keys.get(entry["id"], set())
        names.discard("")
        return names

    restore_count = 0
    for _, event_id, discord_id in sorted(released):
        for send in snap.sends:
            entry = original.get(send["id"])
            if (
                send["event_id"] != event_id
                or entry is None
                or not voided[entry["id"]]
                or discord_id not in aliases(send, guard=False)
            ):
                continue
            siblings = [
                s
                for s in snap.sends
                if s["event_id"] == event_id
                and s["recipient_id"] == send["recipient_id"]
            ]
            guards = {current.get(send["recipient_id"], "")}
            for sibling in siblings:
                guards |= aliases(sibling, guard=True)
            if any((org_id, event_id, name) in held for name in guards) or any(
                earns[s["id"]] for s in siblings if s["id"] != send["id"]
            ):
                continue
            earns[send["id"]] = True
            voided[entry["id"]] = False
            restore_count += 1
            months.add(_month(entry["occurred_at"], zone))
    return void_count, restore_count, months


def _plan(
    org: Organization,
    *,
    expected_mode: str,
    expected_revision: int,
    desired_mode: str,
) -> tuple[CreditModePlan, _Snapshot]:
    if expected_mode not in CreditMode.values or desired_mode not in CreditMode.values:
        raise ReconciliationError("invalid_credit_mode")
    policy = PromotionCreditPolicy.objects.filter(organization=org).first()
    current = (policy.credit_mode, policy.revision) if policy else (CreditMode.EVENT, 1)
    if (expected_mode, expected_revision) != current:
        raise ReconciliationError("stale_policy")
    snap = _snapshot(org, policy)
    if any(r.credit_mode != expected_mode for r in snap.receipts):
        raise ReconciliationError("credit_mode_mismatch")
    zone = resolve_org_tz(org)
    receipt_ids = {r.pk for r in snap.receipts}
    live = [
        e
        for e in snap.entries
        if e["external_contact_id"] in receipt_ids
        and e["kind"] == PROMO
        and not e["voided"]
    ]
    counts: Counter[str] = Counter({status: 0 for status in PointStatus.values})
    months: set[str] = set()
    changed = expected_mode != desired_mode
    if changed:
        settled = _settled(snap, desired_mode)
        voided_local, restored_local, months = _local_changes(
            snap, org.pk, settled, zone
        )
        months |= {_month(e["occurred_at"], zone) for e in live}
        months |= {
            _month(r.recorded_at, zone)
            for r in snap.receipts
            if settled[r.pk] == PointStatus.CREDITED
        }
    else:
        settled = {r.pk: r.point_status for r in snap.receipts}
        voided_local = restored_local = 0
    counts.update(settled.values())
    counts.update(
        {
            "receipts": len(snap.receipts),
            "live_credits": len(live),
            "voids": len(live) + voided_local if changed else 0,
            "new_awards": counts[PointStatus.CREDITED] if changed else 0,
            "voided_local": voided_local,
            "restored_local": restored_local,
        }
    )
    digest = _hash(
        {
            "org": org.pk,
            "expected_mode": expected_mode,
            "expected_revision": expected_revision,
            "desired_mode": desired_mode,
            "fingerprint": snap.fingerprint,
            "counts": dict(counts),
            "months": sorted(months),
            "events": snap.event_ids,
        }
    )
    plan = CreditModePlan(
        org_id=org.pk,
        expected_mode=expected_mode,
        expected_revision=expected_revision,
        desired_mode=desired_mode,
        receipt_state_fingerprint=snap.fingerprint,
        counts=MappingProxyType(dict(counts)),
        affected_months=tuple(sorted(months)),
        event_ids=snap.event_ids,
        config_mode=snap.config_mode,
        digest=digest,
    )
    return plan, snap


def plan_credit_mode_change(
    org: Organization,
    *,
    expected_mode: str,
    expected_revision: int,
    desired_mode: str,
) -> CreditModePlan:
    """Dry-run: the deterministic plan, read without writing anything."""
    plan, _ = _plan(
        org,
        expected_mode=expected_mode,
        expected_revision=expected_revision,
        desired_mode=desired_mode,
    )
    return plan


def _actual_counts(
    receipts: Iterable[ExternalPromotionReceipt], first_new_entry: int, org_id: int
) -> dict[str, int]:
    counts: Counter[str] = Counter({status: 0 for status in PointStatus.values})
    counts.update(r.point_status for r in receipts)
    created = Counter(
        ContributionEntry.objects.nocache()
        .filter(organization_id=org_id, pk__gt=first_new_entry)
        .values_list("kind", flat=True)
    )
    counts["new_awards"] = created[PROMO]
    counts["voids"] = created[VOID]
    counts["restored_local"] = created[RESTORE]
    return dict(counts)


def _check_args(operator: str, expected_digest: str) -> str:
    if not isinstance(operator, str) or not operator.strip():
        raise ReconciliationError("operator_required")
    if len(operator.strip()) > MAX_OPERATOR_LENGTH:
        raise ReconciliationError("operator_required")
    if not isinstance(expected_digest, str) or len(expected_digest) != 64:
        raise ReconciliationError("expected_digest_required")
    return operator.strip()


def apply_credit_mode_change(
    org_id: int,
    *,
    expected_mode: str,
    expected_revision: int,
    desired_mode: str,
    expected_digest: str,
    operator: str,
) -> CreditModePlan:
    """Apply a reviewed plan atomically; raises ``ReconciliationError``
    (``stale_plan``, ``stale_policy``, ``reconciliation_too_large``, ...)
    with nothing written."""
    operator = _check_args(operator, expected_digest)
    with transaction.atomic():
        lock_organization(org_id)
        org = Organization.objects.nocache().get(pk=org_id)
        _, event_ids = _scope(org_id)
        for event_id in event_ids:
            lock_event(event_id)
        plan, snap = _plan(
            org,
            expected_mode=expected_mode,
            expected_revision=expected_revision,
            desired_mode=desired_mode,
        )
        if plan.digest != expected_digest or plan.event_ids != event_ids:
            raise ReconciliationError("stale_plan")
        if expected_mode == desired_mode:
            return plan
        _execute(org, plan, snap, operator)
    log.info(
        "promo_credit_mode_reconciled",
        system="org",
        subsystem="promotion",
        org_id=org_id,
        old_mode=expected_mode,
        new_mode=desired_mode,
        new_revision=expected_revision + 1,
        receipts=plan.counts["receipts"],
        voids=plan.counts["voids"],
        new_awards=plan.counts["new_awards"],
        event_locks=len(event_ids),
    )
    return plan


def _execute(
    org: Organization, plan: CreditModePlan, snap: _Snapshot, operator: str
) -> None:
    receipts = snap.receipts
    first_new_entry = (
        ContributionEntry.objects.nocache().aggregate(top=Max("pk"))["top"] or 0
    )
    previous = {r.pk: points.snapshot(r) for r in receipts}
    keys = {key: r for r in receipts if (key := points.invitation_key(r)) is not None}
    for receipt in receipts:
        if receipt.retracted_at is None:
            points.unsettle(receipt)
    with ExternalPromotionReceipt.credit_mode_update():
        for receipt in receipts:
            receipt.credit_mode = plan.desired_mode
            receipt.save(update_fields=["credit_mode"])
    for receipt in receipts:
        if (
            receipt.retracted_at is None
            and receipt.association_state != AssociationState.QUARANTINED
        ):
            points.settle(receipt)
    for key, receipt in sorted(keys.items()):
        points.resettle_key(key[1], key[2], released_by=receipt)
    policy, _ = PromotionCreditPolicy.objects.get_or_create(organization=org)
    policy.credit_mode = plan.desired_mode
    policy.revision = plan.expected_revision + 1
    policy.save(update_fields=["credit_mode", "revision", "updated_at"])
    adoption = OrgApiPromotionAdoption.objects.filter(organization=org).first()
    if adoption is not None:
        OrgApiPromotionBinding.objects.filter(
            connection_id=adoption.connection_id
        ).update(credit_mode=plan.desired_mode)
    expected = {
        k: v
        for k, v in plan.counts.items()
        if k in (*PointStatus.values, "new_awards", "voids", "restored_local")
    }
    for receipt in receipts:
        receipt.refresh_from_db()
    if _actual_counts(receipts, first_new_entry, org.pk) != expected:
        raise ReconciliationError("plan_divergence")
    OrgLog.objects.bulk_create(
        [
            OrgLog(
                organization=org,
                actor=None,
                action="update_external_contact",
                details={
                    "trigger": "credit_mode_reconciled",
                    "source_contact_id": receipt.source_contact_id,
                    "digest": plan.digest,
                    "previous": previous[receipt.pk],
                    "current": points.snapshot(receipt),
                },
            )
            for receipt in receipts
        ]
    )
    OrgLog.objects.create(
        organization=org,
        actor=None,
        action="reconcile_promotion_credit_mode",
        details={
            "operator": operator,
            "old_mode": plan.expected_mode,
            "new_mode": plan.desired_mode,
            "old_revision": plan.expected_revision,
            "new_revision": policy.revision,
            "binding_updated": adoption is not None,
            **plan.report(),
        },
    )
