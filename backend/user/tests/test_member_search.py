"""`/api/users/search/?scope=org_members`."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from org.models import Organization, OrgUser

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_member_search",
    }
}


@override_settings(CACHES=LOCMEM)
class OrgMemberSearchTest(TestCase):
    """`scope=org_members`: a member searching their own org's members."""

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()
        self.org = Organization.objects.create(name="Home Org")
        self.other_org = Organization.objects.create(name="Away Org")

        self.member = CustomUser.objects.create_user(username="seeker", password="x")
        OrgUser.objects.create(user=self.member, organization=self.org)
        self.mate = CustomUser.objects.create_user(
            username="matejohn", password="x", nickname="MateJohn"
        )
        OrgUser.objects.create(
            user=self.mate, organization=self.org, guild_nickname="Wingman"
        )
        self.outsider = CustomUser.objects.create_user(
            username="outjohn", password="x", nickname="OutJohn"
        )
        OrgUser.objects.create(user=self.outsider, organization=self.other_org)
        self.loner = CustomUser.objects.create_user(username="lonejohn", password="x")
        self.client.force_authenticate(user=self.member)

    def search(self, q: str, **extra: object) -> object:
        params: dict[str, object] = {
            "q": q,
            "org_id": self.org.pk,
            "scope": "org_members",
        }
        params.update(extra)
        return self.client.get("/api/users/search/", params)

    def test_member_gets_only_org_members(self) -> None:
        resp = self.search("john")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([u["pk"] for u in resp.data], [self.mate.pk])

    def test_rows_carry_only_site_wide_fields(self) -> None:
        site_wide = self.client.get("/api/users/search/", {"q": "matejohn"})
        resp = self.search("matejohn")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(set(resp.data[0]), set(site_wide.data[0]))
        for field in ("membership", "membership_label", "guildNickname"):
            self.assertNotIn(field, resp.data[0])

    def test_matches_that_orgs_server_nickname(self) -> None:
        resp = self.search("wingman")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([u["pk"] for u in resp.data], [self.mate.pk])

    def test_other_orgs_server_nickname_not_matched(self) -> None:
        OrgUser.objects.filter(user=self.outsider).update(guild_nickname="Skyfall")
        resp = self.search("skyfall")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, [])

    def test_non_member_is_forbidden(self) -> None:
        self.client.force_authenticate(user=self.loner)
        self.assertEqual(self.search("john").status_code, 403)

    def test_member_of_another_org_is_forbidden(self) -> None:
        self.client.force_authenticate(user=self.outsider)
        self.assertEqual(self.search("john").status_code, 403)

    def test_private_member_list_is_forbidden_to_members(self) -> None:
        self.org.members_private = True
        self.org.save()
        self.assertEqual(self.search("john").status_code, 403)

    def test_org_staff_may_use_it(self) -> None:
        staffer = CustomUser.objects.create_user(username="steward", password="x")
        self.org.staff.add(staffer)
        self.client.force_authenticate(user=staffer)
        resp = self.search("john")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([u["pk"] for u in resp.data], [self.mate.pk])

    def test_unknown_org_is_forbidden(self) -> None:
        self.assertEqual(self.search("john", org_id=999999).status_code, 403)

    def test_missing_org_is_bad_request(self) -> None:
        resp = self.client.get(
            "/api/users/search/", {"q": "john", "scope": "org_members"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_unknown_scope_is_bad_request(self) -> None:
        self.assertEqual(self.search("john", scope="everyone").status_code, 400)

    def test_short_query_is_bad_request(self) -> None:
        self.assertEqual(self.search("j").status_code, 400)

    def test_unauthenticated_is_rejected(self) -> None:
        self.client.logout()
        self.client.force_authenticate(user=None)
        self.assertIn(self.search("john").status_code, [401, 403])

    def test_numeric_query_matches_member_steam_id_only(self) -> None:
        self.mate.steam_account_id = 39735273
        self.mate.save()
        self.outsider.steam_account_id = 39735274
        self.outsider.save()
        resp = self.search("39735273")
        self.assertEqual([u["pk"] for u in resp.data], [self.mate.pk])
        self.assertEqual(self.search("39735274").data, [])

    def test_staff_org_search_unchanged_without_scope(self) -> None:
        staffer = CustomUser.objects.create_user(username="steward2", password="x")
        self.org.staff.add(staffer)
        self.client.force_authenticate(user=staffer)
        resp = self.client.get(
            "/api/users/search/", {"q": "john", "org_id": self.org.pk}
        )
        self.assertEqual(resp.status_code, 200)
        rows = {u["pk"]: u for u in resp.data}
        self.assertEqual(set(rows), {self.mate.pk, self.outsider.pk, self.loner.pk})
        self.assertEqual(rows[self.mate.pk]["membership"], "org")
        self.assertEqual(resp.data[0]["pk"], self.mate.pk)
