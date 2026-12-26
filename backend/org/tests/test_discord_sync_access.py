from collections.abc import Callable

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from common.internal_api.auth import InternalServiceUser
from events.models import Event
from events.permissions import has_event_operator_access, has_event_staff_access
from events.views import _attach_user_can_manage
from league.models import League, LeagueUser
from league.permissions import (
    _is_league_member,
    can_view_league_members,
    can_view_league_members_from_payload,
    has_league_admin_access,
    has_league_staff_access,
)
from org.discord_sync.access import is_departed_org_member
from org.features import FeatureKey, set_org_feature
from org.membership import member_organization_ids
from org.mmr_requests.permissions import can_review_mmr_request, review_flags
from org.mmr_requests.summary import _resolve_access
from org.models import MmrChangeRequest, Organization, OrgUser
from org.permissions import (
    can_view_org_members,
    can_view_org_members_from_payload,
    has_org_promoter_access,
    has_org_staff_access,
    is_org_role_holder,
    org_admin_staff_from_payload,
    org_members_visible_q,
    org_staff_q,
)
from user.serializers import UserSerializer


class DepartedAccessTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="access_owner")
        self.user = CustomUser.objects.create(username="access_member")
        self.org = Organization.objects.create(
            name="Access org", owner=self.owner, members_private=True
        )
        set_org_feature(self.org, FeatureKey.PROMOTION, enabled=True, actor=self.owner)
        self.org.staff.add(self.user)
        self.org.promoters.add(self.user)
        self.membership = OrgUser.objects.create(
            organization=self.org,
            user=self.user,
            is_active=False,
            deactivation_reason="discord_departure",
        )
        self.league = League.objects.create(name="Access league", organization=self.org)
        self.league.admins.add(self.user)
        self.league.staff.add(self.user)
        LeagueUser.objects.create(
            league=self.league, user=self.user, org_user=self.membership
        )
        self.event = Event.objects.create(
            name="Access event",
            organization=self.org,
            created_by=self.owner,
            scheduled_at=timezone.now(),
            tournament_league=self.league,
            host=self.user,
        )
        self.event.helpers.add(self.user)

    def org_payload(self, user: CustomUser) -> dict[str, object]:
        return {
            "pk": self.org.pk,
            "owner": {"pk": self.owner.pk},
            "admins": [
                {"pk": pk} for pk in self.org.admins.values_list("pk", flat=True)
            ],
            "staff": [{"pk": user.pk}],
        }

    def predicates(self, user: CustomUser) -> dict[str, Callable[[], bool]]:
        org_data = self.org_payload(user)
        league_data = {
            "pk": self.league.pk,
            "organization": org_data,
            "admins": [{"pk": user.pk}],
            "staff": [{"pk": user.pk}],
        }
        return {
            "has_org_staff_access": lambda: has_org_staff_access(user, self.org),
            "is_org_role_holder": lambda: is_org_role_holder(user, self.org),
            "has_org_promoter_access": lambda: has_org_promoter_access(user, self.org),
            "can_view_org_members": lambda: can_view_org_members(user, self.org),
            "org_staff_q": lambda: Organization.objects.nocache()
            .filter(pk=self.org.pk)
            .filter(org_staff_q(user.pk))
            .exists(),
            "org_members_visible_q": lambda: Organization.objects.nocache()
            .filter(pk=self.org.pk)
            .filter(org_members_visible_q(user.pk))
            .exists(),
            "org_admin_staff_from_payload": lambda: org_admin_staff_from_payload(
                user, org_data
            )[1],
            "can_view_org_members_from_payload": lambda: can_view_org_members_from_payload(
                user, org_data
            ),
            "has_league_admin_access": lambda: has_league_admin_access(
                user, self.league
            ),
            "has_league_staff_access": lambda: has_league_staff_access(
                user, self.league
            ),
            "_is_league_member": lambda: _is_league_member(user, self.league.pk),
            "can_view_league_members": lambda: can_view_league_members(
                user, self.league
            ),
            "can_view_league_members_from_payload": lambda: can_view_league_members_from_payload(
                user, league_data
            ),
            "event_operator_payload": lambda: _attach_user_can_manage(
                {"id": self.event.pk}, user
            )["user_is_event_operator"],
            "has_event_staff_access": lambda: has_event_staff_access(user, self.event),
            "has_event_operator_access": lambda: has_event_operator_access(
                user, self.event
            ),
        }

    def test_departed_guard_matrix(self) -> None:
        for active in (False, True):
            OrgUser.objects.filter(pk=self.membership.pk).update(is_active=active)
            for name, predicate in self.predicates(self.user).items():
                with self.subTest(predicate=name, active=active):
                    self.assertEqual(predicate(), active)

    def test_owner_admin_never_departed_denied(self) -> None:
        for role in ("owner", "admin"):
            if role == "owner":
                self.org.owner = self.user
                self.org.save(update_fields=["owner"])
                self.owner = self.user
            else:
                self.org.owner = CustomUser.objects.create(username="replacement_owner")
                self.org.save(update_fields=["owner"])
                self.owner = self.org.owner
                self.org.admins.add(self.user)
            for name, predicate in self.predicates(self.user).items():
                with self.subTest(predicate=name, role=role):
                    self.assertTrue(predicate())

    def test_site_admin_bypass_retained(self) -> None:
        for field in ("is_staff", "is_superuser"):
            setattr(self.user, field, True)
            for name, predicate in self.predicates(self.user).items():
                if name in (
                    "is_org_role_holder",
                    "org_staff_q",
                    "org_members_visible_q",
                ):
                    continue
                with self.subTest(predicate=name, field=field):
                    self.assertTrue(predicate())
            setattr(self.user, field, False)

    def test_other_org_roles_unaffected(self) -> None:
        other = Organization.objects.create(name="Other org", owner=self.owner)
        other.staff.add(self.user)
        league = League.objects.create(name="Other league", organization=other)
        league.admins.add(self.user)
        event = Event.objects.create(
            name="Other event",
            organization=other,
            created_by=self.owner,
            scheduled_at=timezone.now(),
            host=self.user,
        )
        self.assertTrue(has_org_staff_access(self.user, other))
        self.assertTrue(has_league_admin_access(self.user, league))
        self.assertTrue(has_event_operator_access(self.user, event))

    def test_public_league_page_unaffected(self) -> None:
        client = APIClient()
        for viewer in (None, self.user):
            client.force_authenticate(viewer)
            with self.subTest(viewer=viewer):
                response = client.get(f"/api/leagues/{self.league.pk}/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["name"], "Access league")

    def test_member_organization_ids_excludes_departed(self) -> None:
        self.assertEqual(
            member_organization_ids(
                self.user, admin_org_ids=[], staff_org_ids=[self.org.pk]
            ),
            [],
        )
        self.org.admins.add(self.user)
        self.assertEqual(
            member_organization_ids(
                self.user, admin_org_ids=[self.org.pk], staff_org_ids=[self.org.pk]
            ),
            [self.org.pk],
        )

    def test_member_organization_ids_keeps_other_memberships(self) -> None:
        other = Organization.objects.create(name="Other membership", owner=self.owner)
        OrgUser.objects.create(organization=other, user=self.user)
        self.assertEqual(
            member_organization_ids(self.user, admin_org_ids=[], staff_org_ids=[]),
            [other.pk],
        )

    def test_plain_inactive_member_cannot_view_rosters(self) -> None:
        self.org.members_private = False
        self.org.save(update_fields=["members_private"])
        self.org.staff.clear()
        self.org.promoters.clear()
        self.league.admins.clear()
        self.league.staff.clear()
        self.assertFalse(can_view_org_members(self.user, self.org))
        self.assertFalse(can_view_league_members(self.user, self.league))

    def test_event_host_and_helper_cannot_bypass_departure(self) -> None:
        self.org.staff.clear()
        self.league.admins.clear()
        self.league.staff.clear()
        self.assertFalse(has_event_operator_access(self.user, self.event))
        self.assertFalse(
            _attach_user_can_manage({"id": self.event.pk}, self.user)[
                "user_is_event_operator"
            ]
        )
        self.event.host = None
        self.event.save(update_fields=["host"])
        self.assertFalse(has_event_operator_access(self.user, self.event))
        self.assertFalse(
            _attach_user_can_manage({"id": self.event.pk}, self.user)[
                "user_is_event_operator"
            ]
        )

    def test_anonymous_access_unchanged(self) -> None:
        user = AnonymousUser()
        self.assertFalse(has_org_staff_access(user, self.org))
        self.assertFalse(can_view_org_members(user, self.org))
        self.assertFalse(can_view_league_members(user, self.league))
        self.assertFalse(has_event_operator_access(user, self.event))

    def test_departure_lookup_is_scoped_and_refreshes(self) -> None:
        self.assertTrue(is_departed_org_member(self.user, self.org.pk))
        self.assertFalse(is_departed_org_member(self.owner, self.org.pk))
        self.assertFalse(is_departed_org_member(AnonymousUser(), self.org.pk))
        self.assertFalse(is_departed_org_member(self.user, None))
        self.assertFalse(is_departed_org_member(InternalServiceUser(), self.org.pk))
        OrgUser.objects.filter(pk=self.membership.pk).update(is_active=True)
        self.assertFalse(is_departed_org_member(self.user, self.org.pk))

    def test_mmr_summary_league_access_tracks_departure(self) -> None:
        self.org.staff.clear()
        for active in (False, True):
            OrgUser.objects.filter(pk=self.membership.pk).update(is_active=active)
            access = _resolve_access(self.user, {self.org.pk}, [self.league])
            with self.subTest(active=active):
                self.assertEqual(access.league_reviewable(self.league.pk), active)
                self.assertEqual(access.league_visible(self.league.pk), active)
        OrgUser.objects.filter(pk=self.membership.pk).update(is_active=False)
        for role in ("owner", "admin"):
            if role == "owner":
                self.org.owner = self.user
                self.org.save(update_fields=["owner"])
            else:
                self.org.owner = self.owner
                self.org.save(update_fields=["owner"])
                self.org.admins.add(self.user)
            access = _resolve_access(self.user, {self.org.pk}, [self.league])
            self.assertTrue(access.league_reviewable(self.league.pk))
            self.assertTrue(access.league_visible(self.league.pk))

    def test_snapshot_league_roles_track_departure(self) -> None:
        other = Organization.objects.create(name="Snapshot other", owner=self.owner)
        other_league = League.objects.create(name="Snapshot other", organization=other)
        other_league.admins.add(self.user)
        other_league.staff.add(self.user)
        for active in (False, True):
            OrgUser.objects.filter(pk=self.membership.pk).update(is_active=active)
            data = UserSerializer(self.user).data
            for key in ("admin_league_ids", "staff_league_ids"):
                with self.subTest(active=active, key=key):
                    self.assertEqual(self.league.pk in data[key], active)
                    self.assertIn(other_league.pk, data[key])
        OrgUser.objects.filter(pk=self.membership.pk).update(is_active=False)
        for role in ("owner", "admin", "is_staff", "is_superuser"):
            self.org.owner = self.user if role == "owner" else self.owner
            self.org.save(update_fields=["owner"])
            self.org.admins.clear()
            if role == "admin":
                self.org.admins.add(self.user)
            self.user.is_staff = role == "is_staff"
            self.user.is_superuser = role == "is_superuser"
            data = UserSerializer(self.user).data
            for key in ("admin_league_ids", "staff_league_ids"):
                with self.subTest(role=role, key=key):
                    self.assertIn(self.league.pk, data[key])

    def test_mmr_review_flags_match_guarded_permissions(self) -> None:
        subject = CustomUser.objects.create(username="review_subject")
        for target in (MmrChangeRequest.Target.ORG, MmrChangeRequest.Target.LEAGUE):
            row = MmrChangeRequest(
                pk=123,
                organization=self.org,
                league=self.league,
                target=target,
                subject_user=subject,
            )
            for active in (False, True):
                OrgUser.objects.filter(pk=self.membership.pk).update(is_active=active)
                with self.subTest(target=target, active=active):
                    self.assertEqual(review_flags(self.user, [row])[row.pk], active)
                    self.assertEqual(
                        review_flags(self.user, [row])[row.pk],
                        can_review_mmr_request(self.user, row),
                    )
            OrgUser.objects.filter(pk=self.membership.pk).update(is_active=False)
            self.org.admins.add(self.user)
            self.assertTrue(review_flags(self.user, [row])[row.pk])
            self.org.admins.clear()
