from django.test import TestCase

from notifications.models import Granularity, OrgNotificationPolicy
from notifications.policy import effective_catalog
from tests.data.notifications import ESSENTIAL_KEYS, OPT_OUT_GROUPS, ORG_NAME
from tests.populate.notifications import populate_notifications_data


class NotificationsPopulateTest(TestCase):
    def test_preset_policy_is_idempotent(self) -> None:
        populate_notifications_data()
        populate_notifications_data()
        policy = OrgNotificationPolicy.objects.nocache().get(
            organization__name=ORG_NAME
        )
        self.assertEqual(policy.opt_out_groups, list(OPT_OUT_GROUPS))
        self.assertEqual(policy.essential_keys, list(ESSENTIAL_KEYS))
        self.assertEqual(policy.granularity, Granularity.GROUP)
        self.assertEqual(OrgNotificationPolicy.objects.count(), 1)
        catalog = effective_catalog(policy.organization_id)
        self.assertEqual(
            {g.key for g in catalog.groups if g.opt_outable}, set(OPT_OUT_GROUPS)
        )
        self.assertEqual(
            {t.key for t in catalog.types if t.essential and not t.essential_locked},
            set(ESSENTIAL_KEYS),
        )
