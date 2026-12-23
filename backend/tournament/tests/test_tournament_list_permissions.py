from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from tournament.tests.game_lineup_fixtures import LineupFixture

STAFF_ONLY_LISTS: tuple[str, ...] = ("/api/tournaments/", "/api/tournaments-basic/")


class _TournamentListFixture(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.fx = LineupFixture("tlp")
        self.site_staff = CustomUser.objects.create_user(
            username="tlp-site-staff", is_staff=True
        )
        self.member = self.fx.members[0]


@override_settings(CACHEOPS_ENABLED=False)
class TournamentListPermissionTests(_TournamentListFixture):
    def test_full_lists_deny_anonymous(self) -> None:
        for path in (
            *STAFF_ONLY_LISTS,
            "/api/tournaments/?format=json",
            "/api/tournaments.json",
            f"/api/tournaments/?league={self.fx.league.pk}",
            "/api/tournaments-basic/?x=1",
        ):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_full_lists_deny_non_staff(self) -> None:
        self.client.force_authenticate(self.member)
        for path in STAFF_ONLY_LISTS:
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_full_lists_allow_site_staff(self) -> None:
        self.client.force_authenticate(self.site_staff)
        for path in STAFF_ONLY_LISTS:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(
                [t["pk"] for t in response.json()], [self.fx.tournament.pk], path
            )

    def test_full_list_head_is_staff_only(self) -> None:
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.head("/api/tournaments/").status_code, 403)
        self.client.force_authenticate(self.site_staff)
        self.assertEqual(self.client.head("/api/tournaments/").status_code, 200)

    def test_detail_and_viewer_stay_public(self) -> None:
        pk = self.fx.tournament.pk
        for path in (
            f"/api/tournaments/{pk}/",
            f"/api/tournaments/{pk}/viewer/",
            f"/api/tournaments-basic/{pk}/",
        ):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_lightweight_list_stays_public(self) -> None:
        response = self.client.get(
            "/api/tournaments-list/", {"search": self.fx.tournament.name}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([t["pk"] for t in response.json()], [self.fx.tournament.pk])


class TournamentListCacheTests(_TournamentListFixture):
    def test_staff_primed_list_is_not_served_to_anonymous(self) -> None:
        self.client.force_authenticate(self.site_staff)
        for path in STAFF_ONLY_LISTS:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.client.force_authenticate(None)
        for path in STAFF_ONLY_LISTS:
            self.assertEqual(self.client.get(path).status_code, 403, path)
