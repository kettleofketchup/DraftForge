from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from notifications.models import (
    DeliveryStatus,
    Granularity,
    MessageDelivery,
    NotificationPreference,
    OrgNotificationPolicy,
)
from notifications.registry import GROUPS, MESSAGE_TYPES
from notifications.tests.base import (
    NotificationTestCase,
    make_event,
    make_org,
    make_user,
)
from user.discord_accounts import merge_discord_accounts


class PolicyModelTests(NotificationTestCase):
    def test_new_policy_starts_at_registry_defaults(self) -> None:
        policy = OrgNotificationPolicy.objects.create(organization=self.org)
        self.assertEqual(
            policy.opt_out_groups,
            [g.key.value for g in GROUPS if g.opt_outable_default],
        )
        self.assertEqual(
            policy.essential_keys,
            [m.key.value for m in MESSAGE_TYPES if m.essential_default],
        )
        self.assertEqual(policy.group_overrides, {})
        self.assertEqual(policy.granularity, Granularity.GROUP)
        self.assertTrue(policy.dm_fallback_ephemeral)
        policy.full_clean()

    def _clean(self, **fields: object) -> None:
        OrgNotificationPolicy(organization=self.org, **fields).full_clean()

    def test_clean_rejects_unknown_group(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self._clean(opt_out_groups=["roster_changes", "nope"])
        self.assertIn("opt_out_groups", ctx.exception.message_dict)

    def test_clean_rejects_locked_group_opt_out(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self._clean(opt_out_groups=["conduct"])
        self.assertIn("opt_out_groups", ctx.exception.message_dict)

    def test_clean_rejects_unknown_and_duplicate_keys(self) -> None:
        for keys in (["rsvp.nope"], ["rsvp.promotion", "rsvp.promotion"], "x"):
            with self.subTest(keys=keys), self.assertRaises(ValidationError) as ctx:
                self._clean(essential_keys=keys)
            self.assertIn("essential_keys", ctx.exception.message_dict)

    def test_clean_group_overrides(self) -> None:
        self._clean(group_overrides={"roster_changes": {"label": "Roster news"}})
        bad: list[object] = [
            {"nope": {"label": "x"}},
            {"roster_changes": {"color": "red"}},
            {"roster_changes": {"label": "  "}},
            {"roster_changes": {"label": "x" * 101}},
            {"roster_changes": "x"},
            ["roster_changes"],
        ]
        for overrides in bad:
            with (
                self.subTest(overrides=overrides),
                self.assertRaises(ValidationError) as ctx,
            ):
                self._clean(group_overrides=overrides)
            self.assertIn("group_overrides", ctx.exception.message_dict)

    def test_locked_keys_need_not_be_listed(self) -> None:
        self._clean(essential_keys=[])

    def test_registry_growth_adopts_defaults_for_new_entries(self) -> None:
        policy = OrgNotificationPolicy(
            organization=self.org,
            opt_out_groups=["roster_changes"],
            essential_keys=["rsvp.confirm_request", "rsvp.retired"],
            known_groups=["roster_changes", "pre_game_reminders"],
            known_keys=["rsvp.confirm_request", "rsvp.promotion", "rsvp.retired"],
        )
        groups = policy.effective_opt_out_groups()
        self.assertIn("series_updates", groups)
        self.assertNotIn("pre_game_reminders", groups)
        keys = policy.effective_essential_keys()
        self.assertIn("rsvp.reachability_check", keys)
        self.assertNotIn("rsvp.promotion", keys)
        self.assertNotIn("rsvp.retired", keys)
        policy.save()
        policy.refresh_from_db()
        self.assertEqual(policy.essential_keys, keys)
        self.assertEqual(policy.known_keys, [m.key.value for m in MESSAGE_TYPES])
        self.assertEqual(policy.known_groups, [g.key.value for g in GROUPS])


class PreferenceModelTests(NotificationTestCase):
    def test_scope_validation(self) -> None:
        for scope in ("group:roster_changes", "type:rsvp.promotion"):
            NotificationPreference(user=self.user, scope=scope).full_clean()
        for scope in ("group:nope", "type:rsvp.nope", "roster_changes", "grp:x"):
            with self.subTest(scope=scope), self.assertRaises(ValidationError):
                NotificationPreference(user=self.user, scope=scope).full_clean()

    def test_one_global_row_per_scope(self) -> None:
        NotificationPreference.objects.create(user=self.user, scope="group:x_a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            NotificationPreference.objects.create(user=self.user, scope="group:x_a")

    def test_one_org_row_per_scope(self) -> None:
        other = make_org()
        NotificationPreference.objects.create(
            user=self.user, organization=self.org, scope="group:x_a"
        )
        NotificationPreference.objects.create(
            user=self.user, organization=other, scope="group:x_a"
        )
        NotificationPreference.objects.create(user=self.user, scope="group:x_a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            NotificationPreference.objects.create(
                user=self.user, organization=self.org, scope="group:x_a"
            )

    def test_scope_prefix_check_constraint(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            NotificationPreference.objects.create(user=self.user, scope="bad")


class DeliveryModelTests(NotificationTestCase):
    def _delivery(self, **fields: object) -> MessageDelivery:
        base: dict[str, object] = {
            "message_key": "rsvp.promotion",
            "group_key": "roster_changes",
            "channel": "dm",
        }
        base.update(fields)
        return MessageDelivery.objects.create(**base)

    def test_save_fills_refs(self) -> None:
        event = make_event(self.org, self.user)
        row = self._delivery(recipient=self.user, organization=self.org, event=event)
        self.assertEqual(row.recipient_ref, self.user.pk)
        self.assertEqual(row.organization_ref, self.org.pk)
        self.assertEqual(row.event_ref, event.pk)
        self.assertIsNone(row.tournament_ref)
        self.assertEqual(row.status, DeliveryStatus.PENDING)

    def test_repointing_fk_with_update_fields_moves_ref(self) -> None:
        other = make_user()
        row = self._delivery(recipient=self.user)
        row.recipient = other
        row.save(update_fields=["recipient"])
        row.refresh_from_db()
        self.assertEqual((row.recipient_id, row.recipient_ref), (other.pk, other.pk))

    def test_account_merge_keeps_history_and_preferences(self) -> None:
        drop = make_user()
        keep = make_user()
        row = self._delivery(recipient=drop)
        NotificationPreference.objects.create(
            user=drop, scope="group:roster_changes", opted_out=True
        )
        NotificationPreference.objects.create(
            user=drop, scope="group:series_updates", opted_out=True
        )
        NotificationPreference.objects.create(
            user=keep, scope="group:roster_changes", opted_out=False
        )
        merge_discord_accounts(keep, drop)
        row.refresh_from_db()
        self.assertEqual((row.recipient_id, row.recipient_ref), (keep.pk, keep.pk))
        prefs = dict(
            NotificationPreference.objects.filter(user=keep).values_list(
                "scope", "opted_out"
            )
        )
        self.assertEqual(
            prefs, {"group:roster_changes": False, "group:series_updates": True}
        )

    def test_ref_must_match_live_fk(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            MessageDelivery.objects.bulk_create(
                [
                    MessageDelivery(
                        message_key="rsvp.promotion",
                        group_key="roster_changes",
                        channel="dm",
                        organization=self.org,
                        organization_ref=self.org.pk + 1000,
                    )
                ]
            )

    def test_ref_required_while_fk_set(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            MessageDelivery.objects.bulk_create(
                [
                    MessageDelivery(
                        message_key="rsvp.promotion",
                        group_key="roster_changes",
                        channel="dm",
                        recipient=self.user,
                    )
                ]
            )

    def test_dedupe_key_unique_but_nullable(self) -> None:
        self._delivery()
        self._delivery()
        self._delivery(dedupe_key="k")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self._delivery(dedupe_key="k")
