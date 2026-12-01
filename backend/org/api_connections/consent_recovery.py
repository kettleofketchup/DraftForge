from django.db import transaction

from config.tasks_org_api_sync import org_api_sync_sweep
from org.api_connections.consent_types import Capability


def schedule_consent_reconciliation(
    connection_id: int, capabilities: list[Capability]
) -> None:
    transaction.on_commit(lambda: org_api_sync_sweep.delay(), robust=True)
