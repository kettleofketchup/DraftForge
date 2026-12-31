from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from app.models import CustomUser
from common.internal_api.auth import InternalServiceUser
from org.models import Organization
from org.permissions import (
    is_org_roster_admin,
    is_org_roster_staff,
    roster_staff_org_ids,
)


class RosterPermissionTests(TestCase):
    def setUp(self) -> None:
        self.owner: CustomUser = self.user("roster_owner")
        self.admin: CustomUser = self.user("roster_admin")
        self.staff: CustomUser = self.user("roster_staff")
        self.outsider: CustomUser = self.user("roster_outsider")
        self.superuser: CustomUser = self.user(
            "roster_super", is_staff=True, is_superuser=True
        )
        self.inactive_admin: CustomUser = self.user("roster_inactive", is_active=False)
        self.org: Organization = Organization.objects.create(
            name="Roster Org", owner=self.owner
        )
        self.org.admins.add(self.admin, self.inactive_admin)
        self.org.staff.add(self.staff)

    def user(self, username: str, **fields: bool) -> CustomUser:
        return CustomUser.objects.create_user(
            username=username, password="test", **fields
        )

    def test_roster_admin(self) -> None:
        self.assertTrue(is_org_roster_admin(self.owner, self.org))
        self.assertTrue(is_org_roster_admin(self.admin, self.org))
        for user in (self.staff, self.outsider, self.superuser, AnonymousUser()):
            self.assertFalse(is_org_roster_admin(user, self.org), user)

    def test_roster_staff(self) -> None:
        for user in (self.owner, self.admin, self.staff):
            self.assertTrue(is_org_roster_staff(user, self.org), user)
        for user in (self.outsider, self.superuser, AnonymousUser()):
            self.assertFalse(is_org_roster_staff(user, self.org), user)

    def test_inactive_admin_fails_both(self) -> None:
        self.assertFalse(is_org_roster_admin(self.inactive_admin, self.org))
        self.assertFalse(is_org_roster_staff(self.inactive_admin, self.org))

    def test_roster_admin_of_other_org_fails(self) -> None:
        other = Organization.objects.create(name="Roster Other", owner=self.outsider)
        self.assertFalse(is_org_roster_admin(self.admin, other))
        self.assertFalse(is_org_roster_staff(self.staff, other))

    def test_roster_staff_ids_are_batched_and_scoped(self) -> None:
        other = Organization.objects.create(name="Roster Other", owner=self.outsider)
        ids = [self.org.pk, other.pk]
        for user in (self.owner, self.admin, self.staff):
            with self.subTest(user=user.pk), self.assertNumQueries(1):
                self.assertEqual(roster_staff_org_ids(user, ids), {self.org.pk})
        for user in (self.superuser, self.inactive_admin, AnonymousUser()):
            self.assertEqual(roster_staff_org_ids(user, ids), set())
        with self.assertNumQueries(0):
            self.assertEqual(roster_staff_org_ids(self.staff, []), set())

    def test_internal_service_user_is_never_roster(self) -> None:
        internal = InternalServiceUser()
        self.assertFalse(is_org_roster_admin(internal, self.org))
        self.assertFalse(is_org_roster_staff(internal, self.org))
        with self.assertNumQueries(0):
            self.assertEqual(roster_staff_org_ids(internal, [self.org.pk]), set())
