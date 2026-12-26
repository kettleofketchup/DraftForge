from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization, OrgLog
from orgsites.labels import HOLD, LabelError
from orgsites.models import OrgSiteLabel
from orgsites.services import active_label, held_labels, release_label, set_label


class LabelServiceTests(TestCase):
    def setUp(self) -> None:
        self.actor = CustomUser.objects.create_user(username="label_owner")
        self.org = Organization.objects.create(name="Riverside Dota", owner=self.actor)
        self.other = Organization.objects.create(name="Hillcrest League")

    def assertRefused(self, code: str, org: Organization, raw: str) -> None:
        before = list(OrgSiteLabel.objects.order_by("pk").values())
        with self.assertRaises(LabelError) as ctx:
            set_label(org, raw, actor=self.actor)
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(list(OrgSiteLabel.objects.order_by("pk").values()), before)

    def org_logs(self, org: Organization) -> list[tuple[str, dict[str, Any]]]:
        return list(
            OrgLog.objects.filter(
                organization=org, action__in=["set_subdomain", "release_subdomain"]
            )
            .order_by("pk")
            .values_list("action", "details")
        )

    def release_ago(self, label: str, ago: timedelta) -> None:
        OrgSiteLabel.objects.filter(label=label).update(
            released_at=timezone.now() - ago
        )

    def test_choosing_a_label_makes_it_active_and_logs_it(self) -> None:
        self.assertIsNone(active_label(self.org.pk))
        self.assertEqual(
            set_label(self.org, " Riverside ", actor=self.actor), "riverside"
        )
        self.assertEqual(active_label(self.org.pk), "riverside")
        self.assertEqual(held_labels(self.org.pk), [])
        entry = OrgLog.objects.get(organization=self.org, action="set_subdomain")
        self.assertEqual(entry.details, {"old": None, "new": "riverside"})
        self.assertEqual(entry.actor, self.actor)

    def test_refuses_malformed_and_reserved_labels(self) -> None:
        self.assertRefused("invalid_label", self.org, "https://riverside.df.events/")
        self.assertRefused("reserved_label", self.org, "admin")

    def test_changing_the_label_holds_the_old_one(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        set_label(self.org, "river-dota", actor=self.actor)
        self.assertEqual(active_label(self.org.pk), "river-dota")
        old = OrgSiteLabel.objects.get(label="riverside")
        assert old.released_at is not None
        self.assertEqual(
            held_labels(self.org.pk), [("riverside", old.released_at + HOLD)]
        )
        self.assertEqual(
            self.org_logs(self.org),
            [
                ("set_subdomain", {"old": None, "new": "riverside"}),
                ("set_subdomain", {"old": "riverside", "new": "river-dota"}),
            ],
        )

    def test_saving_the_live_label_again_changes_nothing(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        self.assertEqual(
            set_label(self.org, "Riverside", actor=self.actor), "riverside"
        )
        self.assertEqual(OrgSiteLabel.objects.count(), 1)
        self.assertEqual(held_labels(self.org.pk), [])
        self.assertEqual(len(self.org_logs(self.org)), 1)

    def test_a_live_label_that_became_reserved_can_be_saved_again(self) -> None:
        OrgSiteLabel.objects.create(label="status", organization=self.org)
        self.assertEqual(set_label(self.org, "status", actor=self.actor), "status")

    def test_release_holds_the_label_and_logs_it(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        self.assertIs(release_label(self.org, actor=self.actor), True)
        self.assertIsNone(active_label(self.org.pk))
        self.assertEqual(
            [label for label, _ in held_labels(self.org.pk)], ["riverside"]
        )
        self.assertEqual(
            self.org_logs(self.org)[-1], ("release_subdomain", {"old": "riverside"})
        )

    def test_release_without_a_label_does_nothing(self) -> None:
        self.assertIs(release_label(self.org, actor=self.actor), False)
        self.assertEqual(self.org_logs(self.org), [])

    def test_locking_the_feature_keeps_the_label(self) -> None:
        set_org_feature(self.org, FeatureKey.SUBDOMAIN, enabled=True, actor=None)
        set_label(self.org, "riverside", actor=self.actor)
        set_org_feature(self.org, FeatureKey.SUBDOMAIN, enabled=False, actor=None)
        self.assertEqual(active_label(self.org.pk), "riverside")

    def test_an_active_label_is_taken(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        self.assertRefused("label_taken", self.other, "riverside")

    def test_a_held_label_is_only_free_for_its_org(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        release_label(self.org, actor=self.actor)
        self.release_ago("riverside", HOLD - timedelta(minutes=1))
        self.assertRefused("label_taken", self.other, "riverside")
        set_label(self.org, "riverside", actor=self.actor)
        self.assertEqual(active_label(self.org.pk), "riverside")
        self.assertEqual(OrgSiteLabel.objects.count(), 1)

    def test_another_org_can_claim_a_label_after_the_hold(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        release_label(self.org, actor=self.actor)
        self.release_ago("riverside", HOLD)
        self.assertEqual(held_labels(self.org.pk), [])
        set_label(self.other, "riverside", actor=self.actor)
        self.assertEqual(active_label(self.other.pk), "riverside")
        self.assertIsNone(active_label(self.org.pk))
        self.assertEqual(OrgSiteLabel.objects.count(), 1)

    def test_a_row_without_an_org_is_never_free(self) -> None:
        OrgSiteLabel.objects.create(label="riverside", released_at=timezone.now())
        self.assertRefused("label_taken", self.org, "riverside")
        self.release_ago("riverside", HOLD * 2)
        self.assertRefused("label_taken", self.org, "riverside")

    def test_a_deleted_orgs_label_stays_held(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        self.org.delete()
        row = OrgSiteLabel.objects.get(label="riverside")
        self.assertIsNone(row.organization_id)
        self.assertRefused("label_taken", self.other, "riverside")
        self.release_ago("riverside", HOLD * 2)
        self.assertRefused("label_taken", self.other, "riverside")

    def test_a_row_pointing_at_a_missing_org_is_never_free(self) -> None:
        OrgSiteLabel.objects.create(
            label="riverside",
            organization_id=999_999,
            released_at=timezone.now() - HOLD * 2,
        )
        self.assertRefused("label_taken", self.org, "riverside")

    def test_the_cap_counts_the_live_name_and_held_ones(self) -> None:
        for label in ("river-one", "river-two", "river-three", "river-four"):
            set_label(self.org, label, actor=self.actor)
        self.assertRefused("too_many_held", self.org, "river-five")

        set_label(self.org, "river-one", actor=self.actor)
        self.assertEqual(active_label(self.org.pk), "river-one")
        self.assertIs(release_label(self.org, actor=self.actor), True)
        self.assertEqual(len(held_labels(self.org.pk)), 4)
        self.assertRefused("too_many_held", self.org, "river-five")

    def test_a_new_name_fits_beside_three_held_ones(self) -> None:
        for label in ("river-one", "river-two", "river-three"):
            set_label(self.org, label, actor=self.actor)
        release_label(self.org, actor=self.actor)
        self.assertEqual(
            set_label(self.org, "river-four", actor=self.actor), "river-four"
        )

    def test_an_ended_hold_does_not_count_towards_the_cap(self) -> None:
        for label in ("river-one", "river-two", "river-three", "river-four"):
            set_label(self.org, label, actor=self.actor)
        self.release_ago("river-one", HOLD)
        self.assertEqual(
            set_label(self.org, "river-five", actor=self.actor), "river-five"
        )
        self.assertRefused("too_many_held", self.org, "river-one")

    def test_a_concurrent_claim_is_label_taken_and_keeps_the_old_label(self) -> None:
        set_label(self.org, "riverside", actor=self.actor)
        with patch.object(OrgSiteLabel, "save", side_effect=[IntegrityError("unique")]):
            self.assertRefused("label_taken", self.org, "river-dota")
        self.assertEqual(active_label(self.org.pk), "riverside")
        self.assertEqual(len(self.org_logs(self.org)), 1)

    def test_only_one_live_row_per_org(self) -> None:
        OrgSiteLabel.objects.create(label="river-one", organization=self.org)
        with (
            self.assertRaisesMessage(IntegrityError, "organization_id"),
            transaction.atomic(),
        ):
            OrgSiteLabel.objects.create(label="river-two", organization=self.org)

    def test_the_organization_column_has_no_database_constraint(self) -> None:
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, OrgSiteLabel._meta.db_table
            )
        self.assertFalse(any(c["foreign_key"] for c in constraints.values()))
