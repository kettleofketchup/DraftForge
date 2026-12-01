import ipaddress
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q, QuerySet
from django.utils import timezone
from rest_framework.exceptions import APIException
from tldextract import TLDExtract

from common.safe_http.origin import InvalidOriginError, canonical_origin
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiOriginSuppression,
)
from org.models_api_consent import OPEN_CHALLENGE_STATES

DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
PROOF_WINDOW = timedelta(minutes=15)
CONNECTION_COOLDOWN = timedelta(minutes=10)
UNANSWERED = frozenset({"expired", "undelivered", "unknown_connection"})
_extract = TLDExtract(
    suffix_list_urls=(),
    cache_dir=None,
    include_psl_private_domains=True,
    fallback_to_snapshot=True,
)


class ConsentLimitError(APIException):
    def __init__(
        self,
        code: str,
        *,
        status: int = 429,
        next_allowed_at: datetime | None = None,
    ) -> None:
        self.code: str = code
        self.status_code: int = status
        self.next_allowed_at: datetime | None = next_allowed_at
        detail: dict[str, str] = {"code": code, "detail": code}
        if next_allowed_at is not None:
            detail["next_allowed_at"] = next_allowed_at.isoformat()
        super().__init__(detail, code=code)


def destination_keys(origin: str) -> tuple[str, str]:
    canonical = canonical_origin(origin)
    host = urlsplit(canonical).hostname or ""
    try:
        domain = str(ipaddress.ip_address(host))
    except ValueError:
        result = _extract(host)
        domain = (
            f"{result.domain}.{result.suffix}"
            if result.domain and result.suffix
            else ".".join(host.split(".")[-2:])
        )
    return canonical, domain


def operator_blocked(origin: str, *, organization_id: int, now: datetime) -> bool:
    origin, domain = destination_keys(origin)
    for entry in settings.ORG_API_CONSENT_BLOCKED_ORIGINS:
        try:
            if canonical_origin(entry) == origin:
                return True
        except InvalidOriginError:
            try:
                if entry.rstrip(".").encode("idna").decode("ascii").lower() == domain:
                    return True
            except UnicodeError:
                continue
    return OrgApiOriginSuppression.objects.filter(
        Q(until__isnull=True) | Q(until__gt=now),
        Q(org__isnull=True) | Q(org_id=organization_id),
        Q(kind="origin", key=origin) | Q(kind="domain", key=domain),
        reason="operator",
    ).exists()


def lock_destination_budgets(
    origin: str, domain: str
) -> list[OrgApiConsentOriginBudget]:
    budgets: list[OrgApiConsentOriginBudget] = []
    for kind, key in (("origin", origin), ("domain", domain)):
        row, _ = OrgApiConsentOriginBudget.objects.get_or_create(
            key=key, defaults={"kind": kind}
        )
        budgets.append(
            OrgApiConsentOriginBudget.objects.select_for_update().get(pk=row.pk)
        )
    return budgets


def _until(suppressions: QuerySet[OrgApiOriginSuppression]) -> datetime | None:
    if suppressions.filter(until__isnull=True).exists():
        return None
    return suppressions.aggregate(last=Max("until"))["last"]


def check_suppression(
    connection: OrgApiConnection,
    *,
    origin: str,
    domain: str,
    now: datetime,
    is_renewal: bool,
) -> None:
    if operator_blocked(origin, organization_id=connection.organization_id, now=now):
        raise ConsentLimitError("consent_origin_blocked", status=409)
    active = OrgApiOriginSuppression.objects.filter(
        Q(until__isnull=True) | Q(until__gt=now)
    )
    unanswered = active.filter(
        Q(kind="origin", key=origin) | Q(kind="domain", key=domain),
        org_id=connection.organization_id,
        reason="unanswered",
    )
    opted_out = active.filter(
        kind="origin", key=origin, org__isnull=True, reason="opted_out"
    )
    rows = unanswered if is_renewal else (unanswered | opted_out)
    if rows.exists():
        raise ConsentLimitError(
            "consent_origin_suppressed", next_allowed_at=_until(rows)
        )


def _daily_limit(rows: QuerySet[OrgApiConsentChallenge], limit: int, code: str) -> None:
    if rows.count() >= limit:
        first = rows.order_by("created_at").values_list("created_at", flat=True).first()
        raise ConsentLimitError(code, next_allowed_at=first + DAY)


def check_admission_limits(
    connection: OrgApiConnection,
    *,
    origin: str,
    domain: str,
    now: datetime,
    is_renewal: bool,
    budgets: list[OrgApiConsentOriginBudget],
    exclude_challenge: OrgApiConsentChallenge | None = None,
) -> None:
    check_suppression(
        connection, origin=origin, domain=domain, now=now, is_renewal=is_renewal
    )
    rows = OrgApiConsentChallenge.objects.all()
    if exclude_challenge is not None:
        rows = rows.exclude(pk=exclude_challenge.pk)
    connection_rows = rows.filter(connection=connection)
    opened = connection_rows.filter(state__in=OPEN_CHALLENGE_STATES).first()
    if opened is not None:
        raise ConsentLimitError(
            "consent_cooldown",
            status=409,
            next_allowed_at=opened.expires_at or opened.created_at + PROOF_WINDOW,
        )
    sent_at = connection_rows.aggregate(last=Max("sent_at"))["last"]
    if sent_at is not None and sent_at + CONNECTION_COOLDOWN > now:
        raise ConsentLimitError(
            "consent_cooldown", next_allowed_at=sent_at + CONNECTION_COOLDOWN
        )
    daily = rows.filter(created_at__gt=now - DAY)
    _daily_limit(daily.filter(connection=connection), 6, "consent_daily_limit")
    _daily_limit(
        daily.filter(organization_id=connection.organization_id),
        20,
        "consent_daily_limit",
    )
    for budget in budgets:
        field = "origin" if budget.kind == "origin" else "registrable_domain"
        last_sent_at = (
            rows.filter(**{field: budget.key}).aggregate(last=Max("sent_at"))["last"]
            if exclude_challenge is not None
            else budget.last_sent_at
        )
        if last_sent_at is not None and last_sent_at + MINUTE > now:
            raise ConsentLimitError(
                "consent_origin_limited", next_allowed_at=last_sent_at + MINUTE
            )
        destination = daily.filter(**{field: budget.key})
        pool = destination.filter(is_renewal=is_renewal)
        _daily_limit(pool, 60 if is_renewal else 30, "consent_origin_limited")
        if not is_renewal:
            orgs = pool.values("organization_id").annotate(last=Max("created_at"))
            last_by_org = {row["organization_id"]: row["last"] for row in orgs}
            if connection.organization_id not in last_by_org and len(last_by_org) >= 5:
                raise ConsentLimitError(
                    "consent_origin_limited",
                    next_allowed_at=min(last_by_org.values()) + DAY,
                )


def next_admission_at(
    connection: OrgApiConnection, *, now: datetime
) -> datetime | None:
    if not connection.outbound_base_url:
        return None
    try:
        origin, domain = destination_keys(connection.outbound_base_url)
    except InvalidOriginError:
        return None
    budgets = list(
        OrgApiConsentOriginBudget.objects.filter(key__in=[origin, domain]).order_by(
            "kind"
        )
    )
    try:
        check_admission_limits(
            connection,
            origin=origin,
            domain=domain,
            now=now,
            is_renewal=False,
            budgets=budgets,
        )
    except ConsentLimitError as exc:
        return exc.next_allowed_at
    return None


@transaction.atomic
def record_challenge_outcome(
    challenge: OrgApiConsentChallenge,
    *,
    state: str,
    now: datetime | None = None,
    expected_states: tuple[str, ...] | None = None,
    reason: str = "",
) -> bool:
    if state not in UNANSWERED | {"opted_out", "consumed"}:
        raise ValueError("invalid_challenge_outcome")
    now = now or timezone.now()
    connection = OrgApiConnection.objects.select_for_update().get(
        pk=challenge.connection_id
    )
    origin, domain = destination_keys(challenge.origin)
    budgets = lock_destination_budgets(origin, domain)
    current = OrgApiConsentChallenge.objects.select_for_update().get(pk=challenge.pk)
    if expected_states is not None and current.state not in expected_states:
        return False
    previous = current.state
    allowed = set(OPEN_CHALLENGE_STATES)
    if state != "consumed":
        allowed.add("exhausted")
    if state in {"consumed", "expired"}:
        allowed.add("undelivered")
    if previous not in allowed:
        return False
    current.state = state
    current.delivery_reason = reason or current.delivery_reason
    current.save(update_fields=["state", "delivery_reason"])
    if state == "opted_out":
        OrgApiOriginSuppression.objects.update_or_create(
            key=origin,
            kind="origin",
            reason="opted_out",
            org=None,
            defaults={"until": now + timedelta(days=30)},
        )
    if (state in UNANSWERED and previous != "undelivered") or state == "consumed":
        org_key = str(connection.organization_id)
        for budget in budgets:
            streak = (
                0
                if state == "consumed"
                else int(budget.unanswered_by_org.get(org_key, 0)) + 1
            )
            suppress = streak >= 5
            budget.unanswered_by_org = {
                **budget.unanswered_by_org,
                org_key: 0 if suppress else streak,
            }
            budget.save(update_fields=["unanswered_by_org", "updated_at"])
            if suppress:
                OrgApiOriginSuppression.objects.update_or_create(
                    key=budget.key,
                    kind=budget.kind,
                    reason="unanswered",
                    org_id=connection.organization_id,
                    defaults={"until": now + timedelta(days=7)},
                )
    return True
