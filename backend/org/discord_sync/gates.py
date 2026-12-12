from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from rest_framework.exceptions import APIException

from app.models import CustomUser
from org.discord_sync.fence import membership_fence
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipSync,
    OrgUser,
)


class GrantBlocked(APIException):
    def __init__(self, code: str, *, user_id: int | None = None) -> None:
        self.code = code
        self.user_id = user_id
        self.status_code = 409 if code == "membership_check_required" else 400
        super().__init__({"code": code, "error": code}, code=code)


def sync_enabled_for(org_id: int) -> bool:
    return (
        OrgDiscordMembershipSync.objects.nocache()
        .filter(organization_id=org_id, enabled=True)
        .exists()
    )


def request_member_check(
    org: Organization,
    user: CustomUser | None,
    *,
    origin: Literal["grant", "hint"],
    discord_id: str | None = None,
) -> OrgDiscordMembershipCheck:
    with membership_fence(org.pk) as sync:
        current = (
            CustomUser.objects.nocache().get(pk=user.pk) if user is not None else None
        )
        identity = current.discordId if current is not None else discord_id
        if not identity or (current is None and origin != "hint"):
            raise ValueError("Membership checks require a Discord identity")
        check, _ = OrgDiscordMembershipCheck.objects.update_or_create(
            organization=org,
            discord_id=identity,
            origin=origin,
            state="pending",
            defaults={"user": current, "generation": sync.generation},
        )
        return check


def require_member_check(org: Organization, user: CustomUser) -> None:
    request_member_check(org, user, origin="grant")
    raise GrantBlocked("membership_check_required", user_id=user.pk)


def check_scoped_grant(org: Organization, user: CustomUser) -> None:
    member = (
        OrgUser.objects.nocache()
        .select_for_update()
        .filter(organization=org, user=user)
        .first()
    )
    if member is not None:
        if not member.is_active:
            raise GrantBlocked("inactive_org_member")
        return
    current = CustomUser.objects.nocache().get(pk=user.pk)
    if current.discordId and sync_enabled_for(org.pk):
        require_member_check(org, current)


@contextmanager
def grant_fence(org: Organization | None) -> Iterator[None]:
    if org is None:
        yield
        return
    try:
        with membership_fence(org.pk):
            yield
    except GrantBlocked as exc:
        if exc.code == "membership_check_required" and exc.user_id is not None:
            user = CustomUser.objects.nocache().get(pk=exc.user_id)
            if user.discordId:
                request_member_check(org, user, origin="grant")
        raise
