from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from app.models import CustomUser
from org.api_connections.consent_limits import ConsentLimitError
from org.api_connections.consent_recovery import attest_destination_consent
from org.models import OrgApiConnection


class Command(BaseCommand):
    help = (
        "Attest destination consent for an org's adopted promotion stream whose "
        "origin is the deployment promotion adaptor origin. Valid for 30 days."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--connection", type=int, required=True)
        parser.add_argument("--capability", required=True, choices=["promotion_push"])
        parser.add_argument("--reason", required=True, help="Audit reason.")
        parser.add_argument("--operator", help="Optional superuser username.")

    def handle(self, *args: Any, **options: Any) -> None:
        actor: CustomUser | None = None
        if options["operator"]:
            actor = CustomUser.objects.filter(username=options["operator"]).first()
            if actor is None:
                raise CommandError("operator_required")
        connection = OrgApiConnection.objects.filter(pk=options["connection"]).first()
        if connection is None:
            raise CommandError("connection_not_found")
        try:
            state = attest_destination_consent(
                connection,
                capability=options["capability"],
                reason=options["reason"],
                actor=actor,
            )
        except ConsentLimitError as exc:
            raise CommandError(exc.code) from None
        granted = state.capabilities.promotion_push
        self.stdout.write(
            f"connection {connection.pk} promotion_push attested until "
            f"{granted.expires_at.isoformat() if granted.expires_at else 'unknown'}"
        )
