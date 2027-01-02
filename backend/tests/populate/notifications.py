from django.db import transaction

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from notifications.models import Granularity, OrgNotificationPolicy
from notifications.policy.store import update_policy
from org.models import Organization
from tests.data.notifications import (
    ADMIN_USERNAME,
    ESSENTIAL_KEYS,
    OPT_OUT_GROUPS,
    ORG_NAME,
)


def populate_notifications_data(force: bool = False) -> None:
    reset_notifications_data()


@transaction.atomic
def reset_notifications_data() -> OrgNotificationPolicy:
    admin, created = CustomUser.objects.get_or_create(username=ADMIN_USERNAME)
    if created:
        admin.set_unusable_password()
        admin.nickname = "Notification Preset Admin"
        admin.save()
    org, _ = Organization.objects.update_or_create(
        name=ORG_NAME,
        defaults={
            "owner": admin,
            "description": "Synthetic organization with a preset notification policy.",
            "timezone": "UTC",
        },
    )
    org.admins.set([admin])
    invalidate_obj(org)
    return update_policy(
        org,
        actor=admin,
        opt_out_groups=list(OPT_OUT_GROUPS),
        essential_keys=list(ESSENTIAL_KEYS),
        group_overrides={},
        granularity=Granularity.GROUP,
        dm_fallback_ephemeral=True,
    )
