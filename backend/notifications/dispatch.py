"""The Celery member-message choke point: plan, send through the DM ledger, record.

No database access: planning and recording go over the internal API
(``notifications.internal_client``) and every DM goes through
``discordbot.dm.send.send_dm``, which owns ledger claims and idempotency.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from discordbot.dm.send import (
    DELIVERED_OUTCOMES,
    DMOutcome,
    DMRequest,
    OnClaimed,
    send_dm,
)
from discordbot.models import DMSubject
from discordbot.utils import JSONDict
from notifications.delivery_map import delivery_status_for, dm_kind_for
from notifications.internal_client import (
    plan_deliveries_remote,
    record_results_remote,
)
from notifications.models.delivery import DeliveryStatus
from notifications.schemas import PLAN_CHUNK, PlanItem, RecipientRef, ResultBody
from telemetry.logging import get_logger

log = get_logger(__name__)

_LOG = {"system": "notifications", "subsystem": "dispatch"}

PLAN_UNAVAILABLE = "plan_unavailable"
RECORD_UNAVAILABLE = "record_unavailable"
SUPPRESSED = "suppressed_opt_out"
# A duplicate whose earlier attempt has no confirmed outcome is sent again
# (the ledger refuses anything it already delivered), unless the member has
# opted out or unlinked Discord since.
_RESEND_STATUSES: frozenset[str] = frozenset(
    {DeliveryStatus.PENDING, DeliveryStatus.FAILED}
)
_PLAN_SKIPS: frozenset[str] = frozenset({SUPPRESSED, "skipped_no_discord"})
_DELIVERED: frozenset[str] = frozenset(str(s) for s in DELIVERED_OUTCOMES)
_UNAVAILABLE: frozenset[str] = frozenset({"ledger_unavailable", PLAN_UNAVAILABLE})


@dataclass(frozen=True, slots=True)
class Recipient:
    """A member, by user pk or (when the caller has no pk) Discord id."""

    user_id: int | None = None
    discord_id: str | None = None
    label: str = ""

    def __post_init__(self) -> None:
        if self.user_id is None and not self.discord_id:
            raise ValueError("Recipient needs a user_id or discord_id")

    @property
    def key(self) -> str:
        return f"u{self.user_id}" if self.user_id is not None else f"d{self.discord_id}"


@dataclass(frozen=True, slots=True)
class MemberDM:
    idempotency_key: str
    subject: tuple[DMSubject, int] | None = None
    tournament_log_id: int | None = None
    context: Mapping[str, object] = field(default_factory=dict)
    content: str | None = None
    embed: JSONDict | None = None
    components: list[JSONDict] | None = None
    flags: int | None = None
    allowed_mentions: JSONDict | None = None
    on_claimed: OnClaimed | None = None


@dataclass(frozen=True, slots=True)
class Target:
    """The planned recipient of a send: always a known user."""

    user_id: int
    discord_user_id: str


Render = Callable[[Recipient, Target], MemberDM]
OnOutcome = Callable[[Recipient, DMOutcome], None]


@dataclass(frozen=True, slots=True)
class RecipientResult:
    recipient: Recipient
    # The DMOutcome status for attempted sends, else the plan outcome
    # (suppressed_opt_out, skipped_no_discord, duplicate, unknown_recipient,
    # plan_unavailable).
    status: str
    delivery_id: int | None = None
    outcome: DMOutcome | None = None


@dataclass(slots=True)
class DispatchSummary:
    message_key: str
    results: list[RecipientResult] = field(default_factory=list)
    auth_rejected: bool = False
    # Outcomes the backend did not store; the rows stay pending and a later
    # plan of the same dedupe scope resolves them.
    unrecorded: int = 0

    def counts(self) -> Counter[str]:
        return Counter(r.status for r in self.results)

    @property
    def delivered(self) -> int:
        return sum(1 for r in self.results if r.status in _DELIVERED)

    @property
    def opted_out(self) -> int:
        return sum(1 for r in self.results if r.status == SUPPRESSED)

    @property
    def unavailable(self) -> int:
        return self.unrecorded + sum(
            1 for r in self.results if r.status in _UNAVAILABLE
        )

    def failed_labels(self) -> list[str]:
        return [
            r.recipient.label or str(r.recipient.user_id or r.recipient.discord_id)
            for r in self.results
            if r.status not in _DELIVERED and r.status != SUPPRESSED
        ]

    @property
    def succeeded(self) -> bool:
        """Something was delivered, or everyone not delivered had opted out."""
        return self.delivered > 0 or (self.opted_out > 0 and not self.failed_labels())

    def failure_note(self) -> str:
        """``. Failed: a, b`` (first ten) and ``. Opted out: N``, when non-empty."""
        note = ""
        failed = self.failed_labels()
        if failed:
            note += f". Failed: {', '.join(failed[:10])}"
        if self.opted_out:
            note += f". Opted out: {self.opted_out}"
        return note


def _chunks(items: Sequence[Recipient]) -> list[Sequence[Recipient]]:
    return [items[i : i + PLAN_CHUNK] for i in range(0, len(items), PLAN_CHUNK)]


def _result_body(item: PlanItem, outcome: DMOutcome) -> ResultBody | None:
    duplicate = outcome.status == "duplicate"
    status = delivery_status_for(
        str(outcome.status),
        ledger_status=None
        if outcome.ledger_status is None
        else str(outcome.ledger_status),
        delivery_status=(item.existing_status or DeliveryStatus.PENDING)
        if item.outcome == "duplicate"
        else DeliveryStatus.PENDING,
    )
    if status is None or item.delivery_id is None:
        return None
    # A mirrored duplicate has no code here; the backend copies the ledger's.
    return ResultBody(
        delivery_id=item.delivery_id,
        status=status,
        error_code=None if duplicate else outcome.error_code,
        http_status=None if duplicate else outcome.http_status,
        dm_id=outcome.ledger_id,
    )


def _resend_skip(item: PlanItem) -> str | None:
    """For a resend-eligible duplicate the member can no longer receive, that skip."""
    if item.outcome == "duplicate" and item.decision in _PLAN_SKIPS:
        return item.decision
    return None


def _should_send(item: PlanItem) -> bool:
    if item.outcome == "send":
        return True
    return (
        item.outcome == "duplicate"
        and item.existing_status in _RESEND_STATUSES
        and item.decision == "send"
    )


def _request(
    kind_key: str,
    recipient: Recipient,
    item: PlanItem,
    message: MemberDM,
    org: int | None,
) -> DMRequest:
    return DMRequest(
        kind=dm_kind_for(kind_key),
        idempotency_key=message.idempotency_key,
        discord_user_id=item.discord_user_id or None,
        recipient_user_id=item.user_id,
        organization_id=org,
        subject=message.subject,
        tournament_log_id=message.tournament_log_id,
        context=message.context,
        content=message.content,
        embed=message.embed,
        components=message.components,
        flags=message.flags,
        allowed_mentions=message.allowed_mentions,
    )


def send_member_message(
    key: str,
    recipients: Sequence[Recipient],
    *,
    organization_id: int | None,
    render: Render,
    event_id: int | None = None,
    tournament_id: int | None = None,
    dedupe_scope: str | None = None,
    on_outcome: OnOutcome | None = None,
) -> DispatchSummary:
    """Plan ``key`` for each recipient, DM the ones policy allows, record the outcomes.

    ``render(recipient, target)`` runs only for recipients that are
    sent. A rejected bot token stops the batch (``summary.auth_rejected``);
    rows not attempted stay pending.
    """
    dm_kind_for(key)
    first: dict[str, Recipient] = {}
    for recipient in recipients:
        first.setdefault(recipient.key, recipient)
    unique = list(first.values())
    summary = DispatchSummary(message_key=str(key))
    for chunk in _chunks(unique):
        plan = plan_deliveries_remote(
            key,
            [RecipientRef(user_id=r.user_id, discord_id=r.discord_id) for r in chunk],
            organization_id=organization_id,
            event_id=event_id,
            tournament_id=tournament_id,
            dedupe_scope=dedupe_scope,
        )
        if plan is None:
            summary.results.extend(RecipientResult(r, PLAN_UNAVAILABLE) for r in chunk)
            continue
        records: list[ResultBody] = []
        try:
            for recipient, item in zip(chunk, plan.items, strict=True):
                skip = _resend_skip(item)
                if (
                    skip is not None
                    and item.existing_status in _RESEND_STATUSES
                    and item.delivery_id is not None
                ):
                    records.append(
                        ResultBody(delivery_id=item.delivery_id, status=skip)
                    )
                    summary.results.append(
                        RecipientResult(recipient, skip, item.delivery_id)
                    )
                    continue
                if not _should_send(item) or item.user_id is None:
                    summary.results.append(
                        RecipientResult(recipient, item.outcome, item.delivery_id)
                    )
                    continue
                message = render(recipient, Target(item.user_id, item.discord_user_id))
                outcome = send_dm(
                    _request(key, recipient, item, message, organization_id),
                    on_claimed=message.on_claimed,
                )
                body = _result_body(item, outcome)
                if body is not None:
                    records.append(body)
                summary.results.append(
                    RecipientResult(
                        recipient, str(outcome.status), item.delivery_id, outcome
                    )
                )
                if on_outcome is not None:
                    on_outcome(recipient, outcome)
                if outcome.auth_rejected:
                    summary.auth_rejected = True
                    break
        finally:
            if records and record_results_remote(records) is None:
                summary.unrecorded += len(records)
        if summary.auth_rejected:
            break
    log.info(
        "member_message_dispatched",
        **_LOG,
        message_key=str(key),
        org_id=organization_id,
        event_id=event_id,
        tournament_id=tournament_id,
        recipients=len(unique),
        auth_rejected=summary.auth_rejected,
        unrecorded=summary.unrecorded,
        **summary.counts(),
    )
    return summary
