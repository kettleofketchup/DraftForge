"""Tests for enhanced search_users endpoint."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import Organization, OrgUser

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_search_users",
    }
}


@override_settings(CACHES=LOCMEM)
class SearchUsersTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()
        self.staff = CustomUser.objects.create_user(
            username="staffuser", password="test123"
        )
        self.client.force_authenticate(user=self.staff)

        # Create org and league
        self.org = Organization.objects.create(name="Test Org")
        self.league = League.objects.create(
            name="Test League", steam_league_id=1, organization=self.org
        )

        # Give staff user org staff access (required by has_org_staff_access)
        self.org.staff.add(self.staff)

        # User in the league (implies org membership)
        self.league_user = CustomUser.objects.create_user(
            username="leagueuser", password="test", nickname="LeagueJohn"
        )
        org_user = OrgUser.objects.create(user=self.league_user, organization=self.org)
        LeagueUser.objects.create(
            user=self.league_user, org_user=org_user, league=self.league
        )

        # User in org only
        self.org_only_user = CustomUser.objects.create_user(
            username="orgonlyuser", password="test", nickname="OrgJohn"
        )
        OrgUser.objects.create(user=self.org_only_user, organization=self.org)

        # User in a different org
        self.other_org = Organization.objects.create(name="Other Org")
        self.other_org_user = CustomUser.objects.create_user(
            username="otherorguser", password="test", nickname="OtherJohn"
        )
        OrgUser.objects.create(user=self.other_org_user, organization=self.other_org)

        # Global user (no org)
        self.global_user = CustomUser.objects.create_user(
            username="globaluser", password="test", nickname="GlobalJohn"
        )

        # User with steam ID. CustomUser.save() syncs steamid <-> steam_account_id
        # via STEAM_ID_64_BASE (76561197960265728), so we set steam_account_id and
        # let save() derive the canonical 64-bit value. Setting both to inconsistent
        # values used to slip past a dead save() override; the sync now runs, so
        # the derived steamid is authoritative.
        self.steam_user = CustomUser.objects.create_user(
            username="steamjohn",
            password="test",
            steam_account_id=39735273,
        )
        self.steam_user.refresh_from_db()  # pick up save()'s derived steamid

    def test_search_by_steamid(self) -> None:
        resp = self.client.get(
            "/api/users/search/", {"q": str(self.steam_user.steamid)}
        )
        self.assertEqual(resp.status_code, 200)
        pks = [u["pk"] for u in resp.data]
        self.assertIn(self.steam_user.pk, pks)

    def test_search_by_steam_account_id(self) -> None:
        resp = self.client.get("/api/users/search/", {"q": "39735273"})
        self.assertEqual(resp.status_code, 200)
        pks = [u["pk"] for u in resp.data]
        self.assertIn(self.steam_user.pk, pks)

    def test_membership_annotation_league(self) -> None:
        resp = self.client.get(
            "/api/users/search/",
            {"q": "leagueuser", "org_id": self.org.pk, "league_id": self.league.pk},
        )
        self.assertEqual(resp.status_code, 200)
        user_data = resp.data[0]
        self.assertEqual(user_data["membership"], "league")
        self.assertEqual(user_data["membership_label"], "Test League")

    def test_membership_annotation_org(self) -> None:
        resp = self.client.get(
            "/api/users/search/",
            {"q": "orgonlyuser", "org_id": self.org.pk, "league_id": self.league.pk},
        )
        self.assertEqual(resp.status_code, 200)
        user_data = resp.data[0]
        self.assertEqual(user_data["membership"], "org")
        self.assertEqual(user_data["membership_label"], "Test Org")

    def test_membership_annotation_other_org(self) -> None:
        resp = self.client.get(
            "/api/users/search/",
            {"q": "otherorguser", "org_id": self.org.pk},
        )
        self.assertEqual(resp.status_code, 200)
        user_data = resp.data[0]
        self.assertEqual(user_data["membership"], "other_org")
        self.assertEqual(user_data["membership_label"], "Other Org")

    def test_membership_annotation_global(self) -> None:
        resp = self.client.get(
            "/api/users/search/",
            {"q": "globaluser", "org_id": self.org.pk},
        )
        self.assertEqual(resp.status_code, 200)
        user_data = resp.data[0]
        self.assertIsNone(user_data["membership"])

    def test_no_context_params_still_works(self) -> None:
        resp = self.client.get("/api/users/search/", {"q": "leagueuser"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data), 1)
        self.assertNotIn("membership", resp.data[0])

    def test_unauthenticated_returns_401(self) -> None:
        self.client.logout()
        resp = self.client.get("/api/users/search/", {"q": "test"})
        self.assertIn(resp.status_code, [401, 403])

    def test_non_staff_cannot_use_org_context(self) -> None:
        """Any authenticated user can search, but org_id requires org staff access."""
        regular = CustomUser.objects.create_user(username="regular", password="test123")
        self.client.force_authenticate(user=regular)
        # Search without org_id — should work
        resp = self.client.get("/api/users/search/", {"q": "leagueuser"})
        self.assertEqual(resp.status_code, 200)
        # Search with org_id — should be denied (no org staff access)
        resp = self.client.get(
            "/api/users/search/",
            {"q": "leagueuser", "org_id": self.org.pk},
        )
        self.assertEqual(resp.status_code, 403)

    def test_short_query_returns_400(self) -> None:
        resp = self.client.get("/api/users/search/", {"q": "a"})
        self.assertEqual(resp.status_code, 400)

    def test_two_char_query_finds_user(self) -> None:
        CustomUser.objects.create_user(username="qz", password="test")
        resp = self.client.get("/api/users/search/", {"q": "qz"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("qz", [u["username"] for u in resp.data])

    def test_max_20_results(self) -> None:
        for i in range(25):
            CustomUser.objects.create_user(
                username=f"bulkuser{i}", password="test", nickname=f"Bulk{i}"
            )
        resp = self.client.get("/api/users/search/", {"q": "bulk"})
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(len(resp.data), 20)

    def test_org_search_matches_that_orgs_guild_nickname(self) -> None:
        dragon = CustomUser.objects.create_user(
            username="dc_account", password="test", discordNickname="Gwaihir"
        )
        OrgUser.objects.create(
            user=dragon, organization=self.org, guild_nickname="DragonClaw"
        )
        resp = self.client.get(
            "/api/users/search/", {"q": "dragon", "org_id": self.org.pk}
        )
        self.assertEqual(resp.status_code, 200)
        rows = {u["pk"]: u for u in resp.data}
        self.assertIn(dragon.pk, rows)
        self.assertEqual(rows[dragon.pk]["guildNickname"], "DragonClaw")

    def test_org_search_guild_nickname_null_for_non_members(self) -> None:
        resp = self.client.get(
            "/api/users/search/", {"q": "globaluser", "org_id": self.org.pk}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.data[0]["guildNickname"])

    def test_other_orgs_guild_nickname_not_matched(self) -> None:
        OrgUser.objects.filter(user=self.other_org_user).update(
            guild_nickname="Featherfall"
        )
        resp = self.client.get(
            "/api/users/search/", {"q": "featherfall", "org_id": self.org.pk}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, [])

    def test_global_search_matches_discord_global_name(self) -> None:
        self.global_user.discordNickname = "Windlord"
        self.global_user.save()
        resp = self.client.get("/api/users/search/", {"q": "windlord"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([u["pk"] for u in resp.data], [self.global_user.pk])

    def test_non_numeric_org_id_falls_back_to_global(self) -> None:
        resp = self.client.get(
            "/api/users/search/", {"q": "globaluser", "org_id": "abc"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([u["pk"] for u in resp.data], [self.global_user.pk])

    def test_plain_query_works(self) -> None:
        resp = self.client.get("/api/users/search/", {"q": "abc"})
        self.assertEqual(resp.status_code, 200)

    def test_non_staff_org_search_is_forbidden(self) -> None:
        regular = CustomUser.objects.create_user(username="regular2", password="x")
        self.client.force_authenticate(user=regular)
        resp = self.client.get(
            "/api/users/search/", {"q": "leagueuser", "org_id": self.org.pk}
        )
        self.assertEqual(resp.status_code, 403)

    def test_org_members_ranked_before_slice(self) -> None:
        for i in range(21):
            CustomUser.objects.create_user(username=f"aaarank{i:02d}", password="test")
        member = CustomUser.objects.create_user(username="zzzrank", password="test")
        OrgUser.objects.create(user=member, organization=self.org)
        resp = self.client.get(
            "/api/users/search/", {"q": "rank", "org_id": self.org.pk}
        )
        self.assertEqual(resp.status_code, 200)
        pks = [u["pk"] for u in resp.data]
        self.assertEqual(len(pks), 20)
        self.assertEqual(pks[0], member.pk)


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
