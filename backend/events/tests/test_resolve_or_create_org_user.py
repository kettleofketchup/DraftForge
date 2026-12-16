from django.test import TestCase

import events.signups.lifecycle
from app.models import CustomUser
from events.constants import MembershipRequirement
from events.discord._shared import _get_org_user
from events.tests.base import EventTestCase
from org.membership import resolve_or_create_org_user
from org.membership import resolve_or_create_org_user as membership_fn
from org.models import Organization, OrgUser


class ResolveOrCreateOrgUserTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create(username="u1")
        self.org = Organization.objects.create(name="Org 1")

    def test_creates_when_missing(self):
        org_user = resolve_or_create_org_user(self.user, self.org)
        self.assertIsInstance(org_user, OrgUser)
        self.assertEqual(org_user.user, self.user)
        self.assertEqual(org_user.organization, self.org)

    def test_reuses_existing(self):
        existing = OrgUser.objects.create(user=self.user, organization=self.org)
        org_user = resolve_or_create_org_user(self.user, self.org)
        self.assertEqual(org_user.pk, existing.pk)

    def test_idempotent(self):
        a = resolve_or_create_org_user(self.user, self.org)
        b = resolve_or_create_org_user(self.user, self.org)
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(
            OrgUser.objects.filter(user=self.user, organization=self.org).count(),
            1,
        )

    def test_is_the_membership_function(self) -> None:
        self.assertIs(
            events.signups.lifecycle.resolve_or_create_org_user, membership_fn
        )


class GetOrgUserLookupOnlyTests(EventTestCase):
    DISCORD_ID = "300000000000000099"

    def test_create_false_never_writes(self) -> None:
        event = self.make_event()
        users, members = CustomUser.objects.count(), OrgUser.objects.count()

        self.assertEqual(
            _get_org_user(event, self.DISCORD_ID, "nobody", create=False),
            (None, None),
        )
        claimable = CustomUser.objects.create_user(username="claimable", password="x")
        users += 1
        self.assertEqual(
            _get_org_user(event, self.DISCORD_ID, "claimable", create=False),
            (None, None),
        )
        claimable.refresh_from_db()
        self.assertFalse(claimable.discordId)
        self.assertEqual(CustomUser.objects.count(), users)
        self.assertEqual(OrgUser.objects.count(), members)

    def test_create_false_returns_existing_rows(self) -> None:
        event = self.make_event()
        user = self.make_user()
        user.discordId = self.DISCORD_ID
        user.save()
        org_user, found = _get_org_user(event, self.DISCORD_ID, create=False)
        self.assertEqual(found, user)
        assert org_user is not None
        self.assertEqual(org_user.user_id, user.pk)

    def test_default_follows_the_event(self) -> None:
        members_only = self.make_event(
            membership_requirement=MembershipRequirement.ORG_MEMBER
        )
        self.assertEqual(
            _get_org_user(members_only, self.DISCORD_ID, "x"), (None, None)
        )
        org_user, user = _get_org_user(self.make_event(), self.DISCORD_ID, "x")
        self.assertIsNotNone(org_user)
        self.assertIsNotNone(user)
