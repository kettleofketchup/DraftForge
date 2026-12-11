"""Member RSVP restrictions: active logic, staff-only API, audit trail."""

from __future__ import annotations

import itertools
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from league.models import League
from org.accounts import merge_member_dependents, repoint_org_attribution
from org.models import MemberRsvpRestriction, Organization, OrgLog, OrgUser
from org.restrictions.queries import active_restriction
from user.models import PositionsModel

_ids = itertools.count(1)


def _user(name: str, **extra: Any) -> CustomUser:
    return CustomUser.objects.create(
        username=f"{name}_{next(_ids)}",
        positions=PositionsModel.objects.create(),
        **extra,
    )


class ActiveRestrictionTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Restriction Org")
        self.member = OrgUser.objects.create(user=_user("m"), organization=self.org)
        self.now = timezone.now()

    def _row(self, **fields: Any) -> MemberRsvpRestriction:
        return MemberRsvpRestriction.objects.create(
            org_user=self.member, reason="late cancels", **fields
        )

    def test_open_ended_restriction_is_active(self) -> None:
        row = self._row()
        self.assertEqual(active_restriction(self.member, self.now), row)

    def test_future_expiry_is_active_past_expiry_is_not(self) -> None:
        row = self._row(expires_at=self.now + timedelta(days=1))
        self.assertEqual(active_restriction(self.member, self.now), row)
        self.assertIsNone(active_restriction(self.member, self.now + timedelta(days=2)))

    def test_lifted_restriction_is_not_active(self) -> None:
        self._row(lifted_at=self.now - timedelta(minutes=1))
        self.assertIsNone(active_restriction(self.member, self.now))

    def test_other_members_restrictions_do_not_apply(self) -> None:
        other = OrgUser.objects.create(user=_user("o"), organization=self.org)
        MemberRsvpRestriction.objects.create(org_user=other, reason="x")
        self.assertIsNone(active_restriction(self.member, self.now))

    def test_registered_with_cacheops(self) -> None:
        self.assertIn("org.memberrsvprestriction", settings.CACHEOPS)


class RestrictionApiTests(TestCase):
    def setUp(self) -> None:
        self.owner = _user("owner")
        self.org = Organization.objects.create(
            name="Restriction API Org", owner=self.owner
        )
        self.admin = _user("admin")
        self.staff = _user("staff")
        self.org.admins.add(self.admin)
        self.org.staff.add(self.staff)
        self.site_admin = _user("site", is_staff=True)
        self.league_staff = _user("league_staff")
        league = League.objects.create(name="Restriction League", organization=self.org)
        league.staff.add(self.league_staff)
        self.other_org_staff = _user("other_staff")
        other_org = Organization.objects.create(name="Other Org")
        other_org.staff.add(self.other_org_staff)
        self.target = _user("target")
        self.member = OrgUser.objects.create(user=self.target, organization=self.org)
        self.plain = _user("plain")
        OrgUser.objects.create(user=self.plain, organization=self.org)
        OrgUser.objects.create(user=self.league_staff, organization=self.org)
        self.client = APIClient()

    def _as(self, user: CustomUser | None) -> APIClient:
        self.client.force_authenticate(user)
        return self.client

    def _member_url(self, user_id: int | None = None) -> str:
        uid = user_id or self.target.pk
        return f"/api/organizations/{self.org.pk}/members/{uid}/rsvp-restrictions/"

    def _lift_url(self, restriction_id: int) -> str:
        return f"{self._member_url()}{restriction_id}/lift/"

    def _add(self, user: CustomUser, **body: Any) -> Any:
        return self._as(user).post(
            self._member_url(), {"reason": "No-shows", **body}, format="json"
        )

    def test_org_staff_roles_can_add_list_and_lift(self) -> None:
        for actor in (self.owner, self.admin, self.staff, self.site_admin):
            with self.subTest(actor=actor.username):
                with capture_logs() as logs:
                    added = self._add(actor)
                self.assertEqual(added.status_code, 201, added.data)
                self.assertTrue(added.data["active"])
                self.assertEqual(added.data["created_by"]["pk"], actor.pk)
                event = next(e for e in logs if e["event"] == "rsvp_restriction_added")
                self.assertEqual(
                    (event["system"], event["subsystem"], event["actor_id"]),
                    ("org", "membership", actor.pk),
                )
                listed = self._as(actor).get(self._member_url())
                self.assertEqual(listed.status_code, 200)
                self.assertEqual(listed.data["active"]["id"], added.data["id"])

                with capture_logs() as logs:
                    lifted = self._as(actor).post(self._lift_url(added.data["id"]))
                self.assertEqual(lifted.status_code, 200, lifted.data)
                self.assertFalse(lifted.data["active"])
                self.assertEqual(lifted.data["lifted_by"]["pk"], actor.pk)
                self.assertTrue(
                    any(e["event"] == "rsvp_restriction_lifted" for e in logs)
                )

        history = self._as(self.owner).get(self._member_url()).data
        self.assertIsNone(history["active"])
        self.assertEqual(len(history["history"]), 4)
        self.assertEqual(MemberRsvpRestriction.objects.count(), 4)
        actions = list(
            OrgLog.objects.filter(organization=self.org, target_user=self.target)
            .order_by("pk")
            .values_list("action", flat=True)
        )
        self.assertEqual(actions, ["add_rsvp_restriction", "lift_rsvp_restriction"] * 4)

    def test_non_staff_are_refused(self) -> None:
        row = MemberRsvpRestriction.objects.create(org_user=self.member, reason="x")
        org_list = f"/api/organizations/{self.org.pk}/rsvp-restrictions/"
        for actor in (self.league_staff, self.plain, self.target, self.other_org_staff):
            with self.subTest(actor=actor.username):
                client = self._as(actor)
                self.assertEqual(client.get(org_list).status_code, 403)
                self.assertEqual(client.get(self._member_url()).status_code, 403)
                self.assertEqual(self._add(actor).status_code, 403)
                self.assertEqual(client.post(self._lift_url(row.pk)).status_code, 403)
        anon = self._as(None)
        self.assertIn(anon.get(org_list).status_code, (401, 403))
        self.assertIn(anon.post(self._lift_url(row.pk)).status_code, (401, 403))
        row.refresh_from_db()
        self.assertIsNone(row.lifted_at)
        self.assertEqual(MemberRsvpRestriction.objects.count(), 1)

    def test_org_list_returns_only_active_rows_without_reason(self) -> None:
        active = MemberRsvpRestriction.objects.create(
            org_user=self.member, reason="secret"
        )
        other = OrgUser.objects.get(user=self.plain)
        MemberRsvpRestriction.objects.create(
            org_user=other, reason="old", lifted_at=timezone.now()
        )
        foreign = OrgUser.objects.create(
            user=_user("foreign"), organization=Organization.objects.create(name="F")
        )
        MemberRsvpRestriction.objects.create(org_user=foreign, reason="elsewhere")
        response = self._as(self.staff).get(
            f"/api/organizations/{self.org.pk}/rsvp-restrictions/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            [
                {
                    "id": active.pk,
                    "user_id": self.target.pk,
                    "expires_at": None,
                    "created_at": response.data[0]["created_at"],
                }
            ],
        )
        self.assertNotIn("reason", response.data[0])

    def test_second_active_restriction_conflicts(self) -> None:
        self.assertEqual(self._add(self.staff).status_code, 201)
        second = self._add(self.staff)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.data["code"], "restriction_active")

    def test_lifting_an_inactive_restriction_conflicts(self) -> None:
        expired = MemberRsvpRestriction.objects.create(
            org_user=self.member,
            reason="x",
            expires_at=timezone.now() - timedelta(hours=1),
        )
        response = self._as(self.staff).post(self._lift_url(expired.pk))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "restriction_inactive")
        expired.refresh_from_db()
        self.assertIsNone(expired.lifted_at)

    def test_expired_restriction_does_not_block_a_new_one(self) -> None:
        MemberRsvpRestriction.objects.create(
            org_user=self.member,
            reason="x",
            expires_at=timezone.now() - timedelta(hours=1),
        )
        self.assertEqual(self._add(self.staff).status_code, 201)

    def test_validation(self) -> None:
        cases: list[dict[str, Any]] = [
            {"reason": ""},
            {"reason": "   "},
            {"reason": "x" * 501},
            {"reason": "ok", "expires_at": "2000-01-01T00:00:00Z"},
        ]
        for body in cases:
            with self.subTest(body=body):
                response = self._as(self.staff).post(
                    self._member_url(), body, format="json"
                )
                self.assertEqual(response.status_code, 400)
        self.assertFalse(MemberRsvpRestriction.objects.exists())

    def test_expiry_is_stored(self) -> None:
        when = (timezone.now() + timedelta(days=3)).replace(microsecond=0)
        response = self._add(self.staff, expires_at=when.isoformat())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(MemberRsvpRestriction.objects.get().expires_at, when)

    def test_non_member_and_foreign_rows_are_not_found(self) -> None:
        stranger = _user("stranger")
        response = self._as(self.staff).post(
            self._member_url(stranger.pk), {"reason": "x"}, format="json"
        )
        self.assertEqual(response.status_code, 404)
        plain_ou = OrgUser.objects.get(user=self.plain)
        theirs = MemberRsvpRestriction.objects.create(org_user=plain_ou, reason="x")
        response = self._as(self.staff).post(self._lift_url(theirs.pk))
        self.assertEqual(response.status_code, 404)


class RestrictionMergeTests(TestCase):
    def test_profile_merge_keeps_history_on_the_kept_membership(self) -> None:
        org = Organization.objects.create(name="Merge Org")
        drop_user, keep_user = _user("drop"), _user("keep")
        drop_ou = OrgUser.objects.create(user=drop_user, organization=org)
        keep_ou = OrgUser.objects.create(user=keep_user, organization=org)
        row = MemberRsvpRestriction.objects.create(
            org_user=drop_ou, reason="x", created_by=drop_user, lifted_by=drop_user
        )
        merge_member_dependents(drop_ou, keep_ou, discard=lambda obj: obj.delete())
        repoint_org_attribution(drop_user, keep_user)
        drop_ou.delete()
        row.refresh_from_db()
        self.assertEqual(
            (row.org_user_id, row.created_by_id, row.lifted_by_id),
            (keep_ou.pk, keep_user.pk, keep_user.pk),
        )

    def test_profile_merge_leaves_one_active_restriction(self) -> None:
        org = Organization.objects.create(name="Merge Org")
        drop_user, keep_user = _user("drop2"), _user("keep2")
        drop_ou = OrgUser.objects.create(user=drop_user, organization=org)
        keep_ou = OrgUser.objects.create(user=keep_user, organization=org)
        older = MemberRsvpRestriction.objects.create(org_user=keep_ou, reason="old")
        newer = MemberRsvpRestriction.objects.create(org_user=drop_ou, reason="new")
        MemberRsvpRestriction.objects.filter(pk=older.pk).update(
            created_at=timezone.now() - timedelta(days=1)
        )
        merge_member_dependents(drop_ou, keep_ou, discard=lambda obj: obj.delete())
        now = timezone.now()
        rows = MemberRsvpRestriction.objects.nocache().filter(org_user=keep_ou)
        self.assertEqual(rows.count(), 2)
        self.assertEqual(list(rows.active(now)), [newer])
        older.refresh_from_db()
        self.assertIsNotNone(older.lifted_at)
