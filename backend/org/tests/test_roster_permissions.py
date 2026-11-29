from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from app.models import CustomUser
from org.models import Organization
from org.permissions import is_org_roster_admin, is_org_roster_staff


class RosterPermissionTests(TestCase):
    def setUp(self) -> None:
        self.owner = self.user("roster_owner")
        self.admin = self.user("roster_admin")
        self.staff = self.user("roster_staff")
        self.outsider = self.user("roster_outsider")
        self.superuser = self.user("roster_super", is_staff=True, is_superuser=True)
        self.inactive_admin = self.user("roster_inactive", is_active=False)
        self.org = Organization.objects.create(name="Roster Org", owner=self.owner)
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
