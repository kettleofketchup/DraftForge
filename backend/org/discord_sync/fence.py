import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar

from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import F

from discordbot.models import DiscordMembershipSource
from org.models import OrgDiscordMembershipSync

_held_orgs: ContextVar[frozenset[int]] = ContextVar(
    "membership_fences", default=frozenset()
)


class FenceBusy(Exception):
    pass


def require_membership_fence(org_id: int) -> None:
    if not connection.in_atomic_block or org_id not in _held_orgs.get():
        raise RuntimeError("Membership mutation requires the organization's fence")


@contextmanager
def membership_fence(
    org_id: int, *, guild_id: str | None = None
) -> Iterator[OrgDiscordMembershipSync]:
    retryable = not connection.in_atomic_block
    for attempt in range(6):
        stack = ExitStack()
        try:
            stack.enter_context(transaction.atomic())
            if guild_id is not None:
                list(
                    DiscordMembershipSource.objects.nocache()
                    .select_for_update()
                    .filter(guild_id=guild_id)
                )
            rows = OrgDiscordMembershipSync.objects.filter(organization_id=org_id)
            if not rows.update(fence_revision=F("fence_revision") + 1):
                try:
                    with transaction.atomic():
                        OrgDiscordMembershipSync.objects.create(
                            organization_id=org_id, fence_revision=1
                        )
                except IntegrityError:
                    if not rows.update(fence_revision=F("fence_revision") + 1):
                        raise
            sync = rows.nocache().get()
        except BaseException as exc:
            stack.__exit__(*sys.exc_info())
            if not (
                isinstance(exc, OperationalError)
                and connection.vendor == "sqlite"
                and "database is locked" in str(exc).lower()
            ):
                raise
            if not retryable or attempt == 5:
                raise FenceBusy("Organization membership fence is busy") from exc
            time.sleep(0.05 * 2**attempt)
        else:
            break
    with stack:
        token = _held_orgs.set(_held_orgs.get() | {org_id})
        try:
            yield sync
        finally:
            _held_orgs.reset(token)
