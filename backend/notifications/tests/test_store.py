from unittest import mock

from django.core.exceptions import ValidationError
from structlog.testing import capture_logs

from notifications.models import (
    Granularity,
    NotificationPreference,
    OrgNotificationPolicy,
)
from notifications.policy import set_preference, store, update_policy
from notifications.tests.base import NotificationTestCase


class UpdatePolicyTests(NotificationTestCase):
    def test_creates_then_updates_with_actor(self) -> None:
        with mock.patch.object(store, "invalidate_after_commit") as invalidate:
            policy = update_policy(
                self.org,
                actor=self.user,
                opt_out_groups=["roster_changes"],
                granularity=Granularity.TYPE,
            )
        invalidate.assert_called_once_with(policy)
        self.assertEqual(policy.updated_by, self.user)
        policy = update_policy(self.org.pk, actor=None, dm_fallback_ephemeral=False)
        self.assertEqual(OrgNotificationPolicy.objects.count(), 1)
        policy.refresh_from_db()
        self.assertEqual(policy.opt_out_groups, ["roster_changes"])
        self.assertEqual(policy.granularity, Granularity.TYPE)
        self.assertFalse(policy.dm_fallback_ephemeral)
        self.assertIsNone(policy.updated_by)

    def test_explicit_edit_after_registry_growth_sticks(self) -> None:
        OrgNotificationPolicy.objects.create(organization=self.org)
        OrgNotificationPolicy.objects.filter(organization=self.org).update(
            known_groups=["roster_changes", "conduct"],
            known_keys=["rsvp.confirm_request"],
        )
        policy = update_policy(
            self.org,
            actor=self.user,
            opt_out_groups=["roster_changes"],
            essential_keys=["rsvp.confirm_request"],
        )
        policy.refresh_from_db()
        self.assertEqual(policy.opt_out_groups, ["roster_changes"])
        self.assertEqual(policy.essential_keys, ["rsvp.confirm_request"])

    def test_untouched_list_still_adopts_new_defaults(self) -> None:
        OrgNotificationPolicy.objects.create(organization=self.org, essential_keys=[])
        OrgNotificationPolicy.objects.filter(organization=self.org).update(
            known_keys=["rsvp.confirm_request"]
        )
        policy = update_policy(self.org, actor=self.user, granularity=Granularity.TYPE)
        self.assertIn("rsvp.promotion", policy.essential_keys)
        self.assertNotIn("rsvp.confirm_request", policy.essential_keys)

    def test_invalid_values_raise_and_write_nothing(self) -> None:
        with self.assertRaises(ValidationError):
            update_policy(self.org, actor=self.user, opt_out_groups=["conduct"])
        self.assertFalse(OrgNotificationPolicy.objects.exists())

    def test_unknown_field_raises(self) -> None:
        with self.assertRaises(TypeError):
            update_policy(self.org, actor=self.user, organization_id=1)

    def test_logs(self) -> None:
        with capture_logs() as logs:
            update_policy(self.org, actor=self.user, granularity=Granularity.TYPE)
        [entry] = [e for e in logs if e["event"] == "policy_updated"]
        self.assertEqual(
            (entry["system"], entry["subsystem"], entry["org_id"]),
            ("notifications", "policy", self.org.pk),
        )


class SetPreferenceTests(NotificationTestCase):
    def test_upserts(self) -> None:
        with mock.patch.object(store, "invalidate_after_commit") as invalidate:
            pref = set_preference(self.user, "group:roster_changes", opted_out=True)
        invalidate.assert_called_once_with(pref)
        set_preference(self.user, "group:roster_changes", opted_out=False)
        set_preference(
            self.user, "group:roster_changes", opted_out=True, organization=self.org
        )
        rows = {
            (p.organization_id, p.opted_out)
            for p in NotificationPreference.objects.filter(user=self.user)
        }
        self.assertEqual(rows, {(None, False), (self.org.pk, True)})

    def test_rejects_bad_scope(self) -> None:
        with self.assertRaises(ValidationError):
            set_preference(self.user, "group:nope", opted_out=True)
        self.assertFalse(NotificationPreference.objects.exists())
