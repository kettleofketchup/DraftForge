from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils import timezone

from common.safe_http.origin import InvalidOriginError, canonical_origin
from org.api_connections.consent import consent_is_valid
from org.api_connections.consent_limits import destination_keys
from org.models import (
    OrgApiConnection,
    OrgApiDestinationConsent,
    OrgApiOriginSuppression,
)
from telemetry.logging import get_logger

log = get_logger(__name__)
OPERATOR = OrgApiOriginSuppression.Reason.OPERATOR


def destination(value: str) -> tuple[str, str]:
    try:
        return "origin", canonical_origin(value)
    except InvalidOriginError:
        pass
    try:
        domain = value.strip().rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise CommandError("invalid_key") from None
    if not domain or "/" in domain or ":" in domain or "." not in domain:
        raise CommandError("invalid_key")
    try:
        _, registrable = destination_keys(f"https://{domain}")
    except InvalidOriginError:
        raise CommandError("invalid_key") from None
    if domain != registrable:
        raise CommandError("invalid_key_use_origin_or_registrable_domain")
    return "domain", domain


class Command(BaseCommand):
    help = (
        "Manage operator blocks on destination origins (https://host[:port]) or "
        "registrable domains. Blocks refuse challenges and end matching consent; "
        "clearing a block never restores consent."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        action = parser.add_mutually_exclusive_group(required=True)
        action.add_argument("--list", action="store_true")
        action.add_argument("--add", metavar="KEY")
        action.add_argument("--clear", metavar="KEY")
        parser.add_argument("--days", type=int, help="Block length; default none.")
        parser.add_argument("--org", type=int, help="Limit a block to one org.")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["list"]:
            self._list()
        elif options["add"]:
            self._add(options["add"], options["days"], options["org"])
        else:
            self._clear(options["clear"], options["org"])

    def _list(self) -> None:
        now = timezone.now()
        rows = OrgApiOriginSuppression.objects.order_by("kind", "key", "reason", "pk")
        for row in rows:
            active = row.until is None or row.until > now
            until = row.until.isoformat() if row.until else "-"
            scope = f"org {row.org_id}" if row.org_id else "global"
            self.stdout.write(
                f"{row.kind}\t{row.key}\t{row.reason}\t{scope}\t{until}"
                f"\t{'active' if active else 'lapsed'}"
            )

    def _add(self, value: str, days: int | None, org_id: int | None) -> None:
        if days is not None and days < 1:
            raise CommandError("invalid_days")
        kind, key = destination(value)
        now = timezone.now()
        until = now + timedelta(days=days) if days is not None else None
        with transaction.atomic():
            OrgApiOriginSuppression.objects.update_or_create(
                kind=kind,
                key=key,
                reason=OPERATOR,
                org_id=org_id,
                defaults={"until": until, "created_at": now},
            )
            ended = self._end_matching_consent(kind, key, org_id)
        log.info(
            "api_connection_origin_suppression_added",
            system="org",
            subsystem="api_connections",
            kind=kind,
            org_id=org_id,
            days=days,
            consents_ended=ended,
        )
        self.stdout.write(f"blocked {kind} {key}; ended {ended} consent(s)")

    def _end_matching_consent(self, kind: str, key: str, org_id: int | None) -> int:
        live = OrgApiDestinationConsent.objects.filter(revoked_at__isnull=True)
        if org_id is not None:
            live = live.filter(connection__organization_id=org_id)
        ended = 0
        for row in live.select_related("connection"):
            origin, domain = destination_keys(row.origin)
            if (origin if kind == "origin" else domain) != key:
                continue
            connection: OrgApiConnection = row.connection
            if not consent_is_valid(connection, row.capability):
                ended += 1
        return ended

    def _clear(self, value: str, org_id: int | None) -> None:
        kind, key = destination(value)
        rows = OrgApiOriginSuppression.objects.filter(
            kind=kind, key=key, reason=OPERATOR
        )
        if org_id is not None:
            rows = rows.filter(org_id=org_id)
        deleted, _ = rows.delete()
        log.info(
            "api_connection_origin_suppression_cleared",
            system="org",
            subsystem="api_connections",
            kind=kind,
            org_id=org_id,
            cleared=deleted,
        )
        self.stdout.write(f"cleared {deleted} operator block(s) on {kind} {key}")
