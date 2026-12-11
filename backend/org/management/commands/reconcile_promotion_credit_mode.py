import json
from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from org.integration.policy_reconciliation import (
    ReconciliationError,
    apply_credit_mode_change,
    plan_credit_mode_change,
)
from org.models import Organization
from org.models_promotion_policy import CreditMode


class Command(BaseCommand):
    help = (
        "Preview historical promotion accounting (dry-run by default, no writes). "
        "Apply only with --apply --expected-digest DIGEST --operator OPERATOR. "
        "Atomic limit: 1,000 receipts and 500 affected events. Deployment imports "
        "remain paused on credit_mode_mismatch until desired config is aligned."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--organization", type=int, required=True)
        parser.add_argument("--expected-mode", choices=CreditMode.values, required=True)
        parser.add_argument("--expected-revision", type=int, required=True)
        parser.add_argument("--desired-mode", choices=CreditMode.values, required=True)
        parser.add_argument(
            "--apply", action="store_true", help="Apply a reviewed preview atomically"
        )
        parser.add_argument("--expected-digest", default="")
        parser.add_argument("--operator", default="")

    def handle(self, *args: Any, **options: Any) -> None:
        params = {
            "expected_mode": options["expected_mode"],
            "expected_revision": options["expected_revision"],
            "desired_mode": options["desired_mode"],
        }
        try:
            if options["apply"]:
                plan = apply_credit_mode_change(
                    options["organization"],
                    expected_digest=options["expected_digest"],
                    operator=options["operator"],
                    **params,
                )
            else:
                org = Organization.objects.nocache().get(pk=options["organization"])
                plan = plan_credit_mode_change(org, **params)
        except (ReconciliationError, Organization.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            json.dumps(
                {"dry_run": not options["apply"], **plan.report()}, sort_keys=True
            )
        )
