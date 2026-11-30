from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from django.utils import timezone

from app.models import CustomUser
from events.constants import SignupStatus
from events.models import Event, EventSignup
from org.models import Organization, OrgUser
from org.promotion.recipients import (
    CandidateSource,
    candidates,
    clamp_days,
    in_pool,
)
from org.tests.test_promotion_api import PromotionApiBase
from tournament.models import Tournament

GUILD_ID = "770000000000000001"
FETCH = "org.promotion.recipients.get_discord_members_data"


def guild_member(
    discord_id: str,
    username: str,
    *,
    joined: datetime,
    nick: str | None = None,
    bot: bool = False,
) -> dict[str, Any]:
    return {
        "user": {
            "id": discord_id,
            "username": username,
            "global_name": f"{username} Global",
            "avatar": None,
            **({"bot": True} if bot else {}),
        },
        "nick": nick,
        "joined_at": joined.isoformat(),
    }


class ClampDaysTest(PromotionApiBase):
    def test_clamps(self) -> None:
        self.assertEqual(clamp_days(None), 30)
        self.assertEqual(clamp_days("x"), 30)
        self.assertEqual(clamp_days("500"), 90)
        self.assertEqual(clamp_days("0"), 1)
        self.assertEqual(clamp_days("14"), 14)


class _SourcesBase(PromotionApiBase):
    def setUp(self) -> None:
        super().setUp()
        self.now = timezone.now()
        self.org.discord_server_id = GUILD_ID
        self.org.save()
        self.sender = self.users["promoter"]
        assert self.sender is not None

    def _signup(self, user: CustomUser, event: Event, *, days_ago: float) -> None:
        signup = EventSignup.objects.create(event=event, user=user)
        EventSignup.objects.filter(pk=signup.pk).update(
            signed_up_at=self.now - timedelta(days=days_ago)
        )

    def _rows(self, source: CandidateSource, **kwargs: Any) -> list[dict[str, Any]]:
        return list(
            candidates(
                self.org,
                self.event,
                n=3,
                sender=self.sender,
                source=source,
                **kwargs,
            )
        )


class ActiveSourceTest(_SourcesBase):
    def test_lists_recent_signups_and_players_newest_first(self) -> None:
        signer = self._user("src_signer")
        self._signup(signer, self.completed_event, days_ago=2)
        stale = self._user("src_stale")
        self._signup(stale, self.completed_event, days_ago=60)

        rows = self._rows(CandidateSource.ACTIVE, days=30)
        names = [r["username"] for r in rows]
        self.assertEqual(names, ["src_signer", "papi_recipient"])
        self.assertIsNotNone(rows[0]["last_active_at"])
        self.assertIsNone(rows[0]["recent_count"])

        names_90 = [r["username"] for r in self._rows(CandidateSource.ACTIVE, days=90)]
        self.assertIn("src_stale", names_90)

    def test_ignores_other_orgs_and_this_event(self) -> None:
        other = self._user("src_other_org")
        self._signup(other, self.other_event, days_ago=1)
        this_event = self._user("src_this_event")
        self._signup(this_event, self.event, days_ago=1)

        names = {
            r["username"]
            for r in self._rows(CandidateSource.ACTIVE, hide_signed_up=False)
        }
        self.assertNotIn("src_other_org", names)
        self.assertNotIn("src_this_event", names)

    def test_excludes_sender_and_declined(self) -> None:
        self._signup(self.sender, self.completed_event, days_ago=1)
        declined = self._user("src_declined")
        self._signup(declined, self.completed_event, days_ago=1)
        EventSignup.objects.create(
            event=self.event, user=declined, status=SignupStatus.REJECTED
        )
        names = {r["username"] for r in self._rows(CandidateSource.ACTIVE)}
        self.assertNotIn(self.sender.username, names)
        self.assertNotIn("src_declined", names)

    def test_tournament_outside_window_not_active(self) -> None:
        old = self._user("src_old_player")
        t = Tournament.objects.create(
            name="Old",
            date_played=self.now - timedelta(days=45),
            league=self.league,
        )
        t.users.add(old)
        self.assertNotIn(
            "src_old_player",
            {r["username"] for r in self._rows(CandidateSource.ACTIVE, days=30)},
        )


class DiscordSourceTest(_SourcesBase):
    def _members(self) -> list[dict[str, Any]]:
        linked = self._user("src_linked")
        self.linked = linked
        return [
            guild_member("990001", "fresh", joined=self.now - timedelta(days=1)),
            guild_member(
                linked.discordId or "",
                "src_linked_dc",
                joined=self.now - timedelta(days=3),
            ),
            guild_member("990002", "oldtimer", joined=self.now - timedelta(days=200)),
            guild_member("990003", "botty", joined=self.now, bot=True),
            guild_member(
                self.sender.discordId or "", "me", joined=self.now - timedelta(hours=1)
            ),
        ]

    def test_newest_first_with_and_without_accounts(self) -> None:
        with patch(FETCH, return_value=self._members()):
            rows = self._rows(CandidateSource.DISCORD, days=30)
        self.assertEqual([r["discordId"] for r in rows][:1], ["990001"])
        self.assertEqual(len(rows), 2)
        fresh, linked = rows
        self.assertIsNone(fresh["user_pk"])
        self.assertEqual(fresh["discordUsername"], "fresh")
        self.assertIsNotNone(fresh["discord_joined_at"])
        self.assertEqual(linked["user_pk"], self.linked.pk)

    def test_search_filters_unlinked_members(self) -> None:
        with patch(FETCH, return_value=self._members()):
            rows = self._rows(CandidateSource.DISCORD, q="FRESH")
        self.assertEqual([r["discordId"] for r in rows], ["990001"])

    def test_no_guild_means_empty(self) -> None:
        self.org.discord_server_id = None
        self.org.save()
        self.assertEqual(self._rows(CandidateSource.DISCORD), [])


class AllMembersSourceTest(_SourcesBase):
    def _member(self, username: str, *, org: Organization | None = None) -> CustomUser:
        user = self._user(username)
        OrgUser.objects.create(user=user, organization=org or self.org)
        return user

    def _names(self, **kwargs: Any) -> list[str]:
        return [r["username"] for r in self._rows(CandidateSource.ALL, **kwargs)]

    def test_includes_never_active_and_long_ago_members(self) -> None:
        self._member("all_never_active")
        old = self._member("all_old_member")
        OrgUser.objects.filter(user=old, organization=self.org).update(
            joined_at=self.now - timedelta(days=100)
        )
        self._signup(old, self.completed_event, days_ago=100)

        rows = {r["username"]: r for r in self._rows(CandidateSource.ALL)}
        for name in ("all_never_active", "all_old_member", "papi_member"):
            self.assertIn(name, rows)
        never = rows["all_never_active"]
        self.assertIsNone(never["last_active_at"])
        self.assertIsNone(never["recent_count"])
        self.assertIsNone(never["discord_joined_at"])

    def test_excludes_non_members(self) -> None:
        self._user("all_outsider")
        self._member("all_other_org_only", org=self.other_org)
        active_outsider = self._user("all_active_outsider")
        self._signup(active_outsider, self.completed_event, days_ago=1)

        names = set(self._names())
        self.assertNotIn("all_outsider", names)
        self.assertNotIn("all_other_org_only", names)
        self.assertNotIn("all_active_outsider", names)

    def test_excludes_unlinked_sender_and_declined(self) -> None:
        unlinked = self._member("all_unlinked")
        unlinked.discordId = None
        unlinked.save()
        blank = self._member("all_blank_discord")
        blank.discordId = ""
        blank.save()
        OrgUser.objects.get_or_create(user=self.sender, organization=self.org)
        declined = self._member("all_declined")
        EventSignup.objects.create(
            event=self.event, user=declined, status=SignupStatus.REJECTED
        )

        names = set(self._names(hide_signed_up=False, hide_messaged=False))
        self.assertNotIn("all_unlinked", names)
        self.assertNotIn("all_blank_discord", names)
        self.assertNotIn(self.sender.username, names)
        self.assertNotIn("all_declined", names)

    def test_multi_org_member_listed_once(self) -> None:
        both = self._member("all_both_orgs")
        OrgUser.objects.create(user=both, organization=self.other_org)
        self.assertEqual(self._names().count("all_both_orgs"), 1)

    def test_ordered_by_username_then_pk(self) -> None:
        for name in ("all_zed", "all_abe", "all_mid"):
            self._member(name)
        rows = self._rows(CandidateSource.ALL)
        names = [r["username"] for r in rows]
        self.assertEqual(names, sorted(names))
        self.assertEqual(len({r["user_pk"] for r in rows}), len(rows))

    def test_pool_size_and_window_do_not_change_audience(self) -> None:
        self._member("all_window_a")
        old = self._member("all_window_b")
        self._signup(old, self.completed_event, days_ago=80)
        baseline = self._names()
        for kwargs in ({"days": 1}, {"days": 90}):
            self.assertEqual(self._names(**kwargs), baseline)
        for n in (1, 10):
            rows = candidates(
                self.org,
                self.event,
                n=n,
                sender=self.sender,
                source=CandidateSource.ALL,
            )
            self.assertEqual([r["username"] for r in rows], baseline)

    def test_discord_cap_does_not_truncate_members(self) -> None:
        for name in ("all_uncapped_a", "all_uncapped_b", "all_uncapped_c"):
            self._member(name)
        baseline = self._names()
        self.assertGreater(len(baseline), 1)
        with patch("org.promotion.recipients.MAX_DISCORD_ROWS", 1):
            self.assertEqual(self._names(), baseline)

    def test_never_fetches_guild_members(self) -> None:
        self._member("all_no_fetch")
        with patch(FETCH, side_effect=AssertionError("guild fetched")) as fetch:
            self.assertIn("all_no_fetch", self._names(days=90))
        fetch.assert_not_called()

    def test_search_stays_within_members(self) -> None:
        self._member("allsearch_member")
        self._user("allsearch_outsider")
        self._member("allsearch_foreign", org=self.other_org)
        self.assertEqual(self._names(q="allsearch"), ["allsearch_member"])
        self.assertEqual(self._names(q="  allsearch  "), ["allsearch_member"])

    def test_blank_search_is_unfiltered(self) -> None:
        self._member("all_blank_q")
        self.assertEqual(self._names(q="   "), self._names())

    def test_guild_nickname_search_uses_selected_org(self) -> None:
        member = self._member("all_nick_member")
        OrgUser.objects.filter(user=member, organization=self.org).update(
            guild_nickname="Zephyrine"
        )
        foreign = self._member("all_nick_foreign", org=self.other_org)
        OrgUser.objects.filter(user=foreign, organization=self.other_org).update(
            guild_nickname="Zephyrine"
        )
        rows = self._rows(CandidateSource.ALL, q="zephyr")
        self.assertEqual([r["username"] for r in rows], ["all_nick_member"])
        self.assertEqual(rows[0]["guildNickname"], "Zephyrine")


class InPoolUnionTest(_SourcesBase):
    def test_active_member_is_in_pool(self) -> None:
        active = self._user("src_pool_active")
        self.assertFalse(in_pool(self.org, self.event, active))
        self._signup(active, self.completed_event, days_ago=5)
        self.assertTrue(in_pool(self.org, self.event, active))

    def test_recent_guild_joiner_is_in_pool(self) -> None:
        joiner = self._user("src_pool_joiner")
        members = [
            guild_member(
                joiner.discordId or "", "j", joined=self.now - timedelta(days=2)
            )
        ]
        with patch(FETCH, return_value=members):
            self.assertTrue(in_pool(self.org, self.event, joiner))
        with patch(FETCH, return_value=[]):
            self.assertFalse(in_pool(self.org, self.event, joiner))


class SourcesApiTest(_SourcesBase):
    def _member_url(self) -> str:
        return f"{self.candidates_url()}discord/"

    def test_candidates_accepts_source_and_days(self) -> None:
        response = self.request(
            "promoter", "get", self.candidates_url(), {"source": "active", "days": 7}
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual((body["source"], body["days"]), ("active", 7))
        self.assertEqual([r["username"] for r in body["rows"]], ["papi_recipient"])

    def test_bad_source_400(self) -> None:
        response = self.request(
            "promoter", "get", self.candidates_url(), {"source": "everyone"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["source"], list)

    def test_resolve_creates_account_then_render_and_send_work(self) -> None:
        members = [guild_member("990777", "newbie", joined=self.now, nick="Newb")]
        with patch(FETCH, return_value=members):
            response = self.request(
                "promoter", "post", self._member_url(), {"discord_id": "990777"}
            )
            self.assertEqual(response.status_code, 200, response.content)
            row = response.json()
            user = CustomUser.objects.get(discordId="990777")
            self.assertEqual(row["user_pk"], user.pk)
            self.assertEqual(user.discordUsername, "newbie")

            again = self.request(
                "promoter", "post", self._member_url(), {"discord_id": "990777"}
            )
            self.assertEqual(again.json()["user_pk"], user.pk)
            self.assertEqual(CustomUser.objects.filter(discordId="990777").count(), 1)

            sent = self.request(
                "promoter",
                "post",
                self.sends_url(),
                {"template_id": None, "recipient_id": user.pk, "text": "Hi"},
            )
            self.assertEqual(sent.status_code, 201, sent.content)

    def test_resolve_rejects_non_member(self) -> None:
        with patch(FETCH, return_value=[]):
            response = self.request(
                "promoter", "post", self._member_url(), {"discord_id": "990778"}
            )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(CustomUser.objects.filter(discordId="990778").exists())

    def test_resolve_needs_promoter(self) -> None:
        response = self.request(
            "member", "post", self._member_url(), {"discord_id": "990779"}
        )
        self.assertEqual(response.status_code, 403)
