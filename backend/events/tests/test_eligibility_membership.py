from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from common.game import GameType
from discordbot.models import (
    DiscordEventMsgSignup,
    DiscordMembershipSource,
    DiscordMessageLog,
)
from discordbot.services.discord_members import GuildMemberRoles
from events.constants import SignupStatus
from events.discord.handlers import (
    handle_decline_button,
    handle_rank_medal_select,
    handle_signup_button,
    handle_signup_modal_submit,
    handle_tentative_button,
)
from events.discord.reactions import handle_reaction_signup
from events.eligibility.checks.membership import membership_reasons
from events.eligibility.context import MembershipFacts
from events.eligibility.fixes import resolve_result
from events.eligibility.membership import membership_facts
from events.eligibility_contract.reasons import EligibilityResult
from events.models import Event, EventSignup
from events.signups.ledger import SignupActor
from events.signups.lifecycle import staff_add_signup
from events.tests.base import EventTestCase
from org.models import OrgDiscordMembershipSync, OrgUser

GUILD = "876543210987654321"
ROLE = "111111111111111111"
OTHER_ROLE = "222222222222222222"
STRANGER = "300000000000000077"
LOOKUP = "events.eligibility.membership.get_member_role_ids"
STEAM_ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
FETCH = "discordbot.services.discord_members._fetch_member_roles"


def _codes(payload: dict[str, object]) -> list[str]:
    return [r["code"] for r in payload["reasons"]]  # type: ignore[index, union-attr]


class MembershipTestCase(EventTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.org.discord_server_id = GUILD
        cls.org.discord_link = "https://discord.gg/abcDEF"
        cls.org.save()

    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()

    def members_only(self, mode: str, **overrides: object) -> Event:
        return self.make_event(
            membership_requirement=mode,
            membership_discord_role_ids=[ROLE] if mode == "discord_role" else [],
            **overrides,
        )

    def outsider(self, name: str, discord_id: str | None = None) -> CustomUser:
        user = CustomUser.objects.create_user(username=name, password="pw")
        if discord_id:
            user.discordId = discord_id
            user.save()
        return user

    def counts(self) -> tuple[int, int, int]:
        return (
            CustomUser.objects.count(),
            OrgUser.objects.count(),
            EventSignup.objects.count(),
        )

    def post(self, event: Event, intent: str = "rsvp") -> object:
        return self.api.post(
            f"/api/events/{event.pk}/signup/", {"intent": intent}, format="json"
        )


class MembershipReasonTests(MembershipTestCase):
    def test_none_requires_nothing(self) -> None:
        event = self.make_event()
        self.assertEqual(
            membership_reasons(event, MembershipFacts(account_known=False)), []
        )

    def test_each_mode(self) -> None:
        cases: list[tuple[str, MembershipFacts, list[str]]] = [
            ("org_member", MembershipFacts(account_known=False), ["account_unknown"]),
            ("org_member", MembershipFacts(org_member=False), ["not_a_member"]),
            ("org_member", MembershipFacts(org_member=True), []),
            ("discord_guild", MembershipFacts(), ["membership_unverified"]),
            ("discord_guild", MembershipFacts(in_guild=False), ["not_a_member"]),
            ("discord_guild", MembershipFacts(in_guild=True), []),
            ("discord_role", MembershipFacts(in_guild=True), ["membership_unverified"]),
            (
                "discord_role",
                MembershipFacts(in_guild=True, role_ids=frozenset({OTHER_ROLE})),
                ["not_a_member"],
            ),
            (
                "discord_role",
                MembershipFacts(in_guild=True, role_ids=frozenset({ROLE})),
                [],
            ),
        ]
        for mode, facts, expected in cases:
            with self.subTest(mode=mode, facts=facts):
                reasons = membership_reasons(self.members_only(mode), facts)
                self.assertEqual([str(r.code) for r in reasons], expected)
                self.assertTrue(all(r.severity == "block" for r in reasons))
                self.assertTrue(all(r.rule == "membership-only" for r in reasons))

    def test_role_mode_without_configured_roles_admits_nobody(self) -> None:
        event = self.make_event(membership_requirement="discord_role")
        facts = MembershipFacts(in_guild=True, role_ids=frozenset({ROLE}))
        self.assertEqual(
            [str(r.code) for r in membership_reasons(event, facts)], ["not_a_member"]
        )


class MembershipFactsTests(MembershipTestCase):
    def test_none_mode_has_no_facts(self) -> None:
        with patch(LOOKUP) as lookup:
            self.assertIsNone(membership_facts(self.make_event(), self.user))
        lookup.assert_not_called()

    def test_org_member_reads_existing_row_only(self) -> None:
        event = self.members_only("org_member")
        user = self.outsider("facts_outsider")
        facts = membership_facts(event, user)
        assert facts is not None
        self.assertFalse(facts.org_member)
        self.assertFalse(OrgUser.objects.filter(user=user).exists())
        member = self.make_user()
        assert (facts := membership_facts(event, member)) is not None
        self.assertTrue(facts.org_member)

    def test_org_member_ignores_departed_membership(self) -> None:
        event = self.members_only("org_member")
        member = self.make_user()
        departed = OrgUser.objects.filter(
            user=member, organization_id=event.organization_id
        ).update(is_active=False)
        self.assertEqual(departed, 1)
        assert (facts := membership_facts(event, member)) is not None
        self.assertFalse(facts.org_member)

    def test_interaction_hint_from_org_guild_is_trusted(self) -> None:
        event = self.members_only("discord_role")
        user = self.outsider("hinted", "300000000000000050")
        with patch(LOOKUP) as lookup:
            facts = membership_facts(event, user, role_ids=[ROLE], guild_id=GUILD)
        lookup.assert_not_called()
        assert facts is not None
        self.assertEqual(facts.role_ids, frozenset({ROLE}))
        self.assertTrue(facts.in_guild)

    def test_hint_from_another_guild_falls_back_to_lookup(self) -> None:
        event = self.members_only("discord_role")
        user = self.outsider("other_guild", "300000000000000051")
        with patch(LOOKUP, return_value=None) as lookup:
            facts = membership_facts(
                event, user, role_ids=[ROLE], guild_id="999999999999999999"
            )
        lookup.assert_called_once_with(GUILD, user.discordId, network=True)
        assert facts is not None
        self.assertIsNone(facts.role_ids)

    def test_user_without_discord_is_unverified(self) -> None:
        event = self.members_only("discord_guild")
        user = self.outsider("no_discord")
        with patch(LOOKUP) as lookup:
            facts = membership_facts(event, user)
        lookup.assert_not_called()
        assert facts is not None
        self.assertIsNone(facts.in_guild)

    def test_org_without_server_is_unverified(self) -> None:
        self.org.discord_server_id = ""
        self.org.save()
        event = self.members_only("discord_guild")
        user = self.outsider("no_server", "300000000000000052")
        with patch(LOOKUP) as lookup:
            facts = membership_facts(event, user)
        lookup.assert_not_called()
        assert facts is not None
        self.assertIsNone(facts.in_guild)


class SyncedMembershipFactsTests(MembershipTestCase):
    """Server mode reads #1233's synced roster before asking Discord."""

    def sync(self, *, healthy: bool = True) -> None:
        now = timezone.now()
        seen = now - (timedelta(minutes=1) if healthy else timedelta(hours=1))
        OrgDiscordMembershipSync.objects.update_or_create(
            organization=self.org,
            defaults={
                "enabled": True,
                "guild_id": GUILD,
                "state": "healthy",
                "last_attempt_at": seen,
                "last_success_at": seen,
            },
        )
        DiscordMembershipSource.objects.create(
            guild_id=GUILD,
            epoch=uuid4(),
            available=True,
            available_until=now + timedelta(seconds=90),
            owner_lease_expires_at=now + timedelta(seconds=90),
        )

    def synced_member(self, discord_id: str) -> CustomUser:
        member = self.make_user()
        member.discordId = discord_id
        member.save()
        return member

    def test_healthy_sync_vouches_for_active_member_without_lookup(self) -> None:
        self.sync()
        event = self.members_only("discord_guild")
        member = self.synced_member("300000000000000060")
        for network in (True, False):
            with self.subTest(network=network), patch(LOOKUP) as lookup:
                facts = membership_facts(event, member, network=network)
                lookup.assert_not_called()
                self.assertEqual(facts, MembershipFacts(org_member=True, in_guild=True))

    def test_absent_or_departed_member_still_looks_up(self) -> None:
        self.sync()
        event = self.members_only("discord_guild")
        outsider = self.outsider("sync_outsider", "300000000000000061")
        departed = self.synced_member("300000000000000062")
        OrgUser.objects.filter(user=departed).update(is_active=False)
        for user in (outsider, departed):
            with (
                self.subTest(user=user.username),
                patch(
                    LOOKUP, return_value=GuildMemberRoles(True, frozenset())
                ) as lookup,
            ):
                facts = membership_facts(event, user)
                lookup.assert_called_once_with(GUILD, user.discordId, network=True)
                assert facts is not None
                self.assertTrue(facts.in_guild)

    def test_unhealthy_sync_falls_back_to_lookup(self) -> None:
        self.sync(healthy=False)
        event = self.members_only("discord_guild")
        member = self.synced_member("300000000000000063")
        with patch(LOOKUP, return_value=None) as lookup:
            facts = membership_facts(event, member)
        lookup.assert_called_once()
        assert facts is not None
        self.assertIsNone(facts.in_guild)

    def test_role_mode_ignores_synced_roster(self) -> None:
        self.sync()
        event = self.members_only("discord_role")
        member = self.synced_member("300000000000000064")
        with patch(LOOKUP, return_value=GuildMemberRoles(True, frozenset())) as lookup:
            facts = membership_facts(event, member)
        lookup.assert_called_once()
        assert facts is not None
        self.assertEqual(facts.role_ids, frozenset())


class WebMembershipTests(MembershipTestCase):
    def test_org_member_refuses_non_member_without_writes(self) -> None:
        event = self.members_only("org_member")
        user = self.outsider("web_outsider")
        self.api.force_authenticate(user)
        before = self.counts()

        resp = self.post(event)

        self.assertEqual(resp.status_code, 400, resp.content)
        body = resp.json()
        self.assertEqual(_codes(body), ["not_a_member"])
        fix = body["reasons"][0]["fixes"][0]
        self.assertEqual(fix["kind"], "join_org")
        self.assertTrue(fix["url"].endswith(f"/organizations/{self.org.pk}"))
        self.assertEqual(self.counts(), before)

    @override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True)
    def test_non_member_is_refused_before_any_steam_lookup(self) -> None:
        event = self.members_only("org_member", require_steam_id=True)
        user = self.outsider("web_outsider_friend_id")
        user.steam_account_id = 123456789
        user.save()
        self.api.force_authenticate(user)
        before = self.counts()

        with patch(STEAM_ENSURE) as ensure:
            resp = self.post(event)

        ensure.assert_not_called()
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("not_a_member", _codes(resp.json()))
        self.assertNotIn("steam_account_not_found", _codes(resp.json()))
        self.assertEqual(self.counts(), before)

    def test_org_member_refuses_tentative_too(self) -> None:
        event = self.members_only("org_member")
        user = self.outsider("web_outsider_maybe")
        self.api.force_authenticate(user)
        before = self.counts()
        resp = self.post(event, "tentative")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(_codes(resp.json()), ["not_a_member"])
        self.assertEqual(self.counts(), before)

    def test_org_member_admits_existing_member(self) -> None:
        event = self.members_only("org_member")
        member = self.make_user()
        self.api.force_authenticate(member)
        resp = self.post(event)
        self.assertEqual(resp.status_code, 201, resp.content)

    def test_none_keeps_auto_join(self) -> None:
        event = self.make_event()
        user = self.outsider("web_auto_join")
        self.api.force_authenticate(user)
        resp = self.post(event)
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertTrue(
            OrgUser.objects.filter(user=user, organization=self.org).exists()
        )

    def test_discord_role_admits_role_holder_and_creates_org_user(self) -> None:
        event = self.members_only("discord_role")
        user = self.outsider("web_role_holder", "300000000000000010")
        self.api.force_authenticate(user)
        with patch(
            LOOKUP, return_value=GuildMemberRoles(True, frozenset({ROLE}))
        ) as lookup:
            resp = self.post(event)
        self.assertEqual(resp.status_code, 201, resp.content)
        lookup.assert_called_once_with(GUILD, "300000000000000010", network=True)
        self.assertTrue(OrgUser.objects.filter(user=user).exists())

    def test_discord_role_refuses_without_role(self) -> None:
        event = self.members_only("discord_role")
        user = self.outsider("web_no_role", "300000000000000011")
        self.api.force_authenticate(user)
        before = self.counts()
        with patch(LOOKUP, return_value=GuildMemberRoles(True, frozenset())):
            resp = self.post(event)
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(_codes(resp.json()), ["not_a_member"])
        self.assertEqual(self.counts(), before)

    def test_discord_modes_refuse_rsvp_and_tentative_without_writes(self) -> None:
        cases = (
            ("discord_guild", GuildMemberRoles(False, frozenset())),
            ("discord_role", GuildMemberRoles(True, frozenset({OTHER_ROLE}))),
            ("discord_role", GuildMemberRoles(False, frozenset())),
        )
        for n, (mode, roles) in enumerate(cases):
            for intent in ("rsvp", "tentative"):
                with self.subTest(mode=mode, roles=roles, intent=intent):
                    event = self.members_only(mode)
                    user = self.outsider(
                        f"web_{mode}_{n}_{intent}",
                        f"30000000000000{n}{len(intent):03d}",
                    )
                    self.api.force_authenticate(user)
                    before = self.counts()
                    with patch(LOOKUP, return_value=roles):
                        resp = self.post(event, intent)
                    self.assertEqual(resp.status_code, 400, resp.content)
                    self.assertEqual(_codes(resp.json()), ["not_a_member"])
                    self.assertEqual(self.counts(), before)
                    self.assertFalse(OrgUser.objects.filter(user=user).exists())

    def test_discord_unavailable_fails_closed_with_discord_fix(self) -> None:
        event = self.members_only("discord_guild")
        DiscordMessageLog.objects.create(
            channel_id="444444444444444444",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=event.pk,
            discord_message_id="555555555555555555",
            success=True,
        )
        user = self.outsider("web_unavailable", "300000000000000012")
        self.api.force_authenticate(user)
        before = self.counts()
        with patch(LOOKUP, return_value=None):
            resp = self.post(event)
        self.assertEqual(resp.status_code, 400, resp.content)
        reason = resp.json()["reasons"][0]
        self.assertEqual(reason["code"], "membership_unverified")
        self.assertEqual(reason["fixes"][0]["kind"], "sign_up_in_discord")
        self.assertTrue(reason["fixes"][0]["url"].startswith("https://discord.com/"))
        self.assertEqual(self.counts(), before)

    def test_eligibility_preview_reports_membership(self) -> None:
        event = self.members_only("org_member")
        user = self.outsider("web_preview")
        self.api.force_authenticate(user)
        resp = self.api.get(f"/api/events/{event.pk}/eligibility/?intent=main")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(resp.json()["admissible"])
        self.assertEqual(_codes(resp.json()), ["not_a_member"])
        self.assertFalse(OrgUser.objects.filter(user=user).exists())

    def test_staff_add_bypasses_membership(self) -> None:
        event = self.members_only("org_member")
        user = self.outsider("staff_added")
        signup = staff_add_signup(
            event,
            user,
            actor=SignupActor.system(),
            acknowledged_codes=["not_a_member"],
            reason="Guest",
        )
        self.assertNotEqual(signup.status, SignupStatus.CANCELLED)


class DiscordMembershipTests(MembershipTestCase):
    def test_org_member_unknown_discord_id_creates_nothing(self) -> None:
        event = self.members_only("org_member")
        before = self.counts()

        for result in (
            handle_signup_button(event.pk, STRANGER, "stranger"),
            handle_tentative_button(event.pk, STRANGER, "stranger"),
            handle_signup_modal_submit(
                event.pk, STRANGER, values={}, game_type=event.game_type
            ),
        ):
            self.assertEqual(result["action"], "refused")
            self.assertEqual(_codes(result), ["account_unknown"])

        self.assertEqual(self.counts(), before)

    def test_org_member_known_non_member_creates_nothing(self) -> None:
        event = self.members_only("org_member")
        self.outsider("discord_outsider", STRANGER)
        before = self.counts()
        result = handle_signup_button(event.pk, STRANGER, "discord_outsider")
        self.assertEqual(_codes(result), ["not_a_member"])
        self.assertEqual(self.counts(), before)

    def test_decline_by_stranger_creates_no_account(self) -> None:
        event = self.members_only("org_member")
        before = self.counts()
        result = handle_decline_button(event.pk, STRANGER, "stranger")
        self.assertEqual(self.counts(), before)
        self.assertEqual(result["action"], "already_declined")

    def test_decline_member_does_not_join_org(self) -> None:
        event = self.members_only("org_member")
        decliner = self.outsider("known_decliner", "300000000000000078")
        handle_decline_button(event.pk, decliner.discordId, "known_decliner")
        self.assertFalse(OrgUser.objects.filter(user=decliner).exists())
        self.assertEqual(
            EventSignup.objects.get(user=decliner).status, SignupStatus.CANCELLED
        )

    def test_none_decline_keeps_phantom_org_user(self) -> None:
        event = self.make_event()
        handle_decline_button(event.pk, STRANGER, "phantom_decliner")
        user = CustomUser.objects.get(discordId=STRANGER)
        self.assertTrue(
            OrgUser.objects.filter(user=user, organization=self.org).exists()
        )

    def test_none_keeps_phantom_creation(self) -> None:
        event = self.make_event()
        handle_signup_button(event.pk, STRANGER, "phantom_clicker")
        user = CustomUser.objects.get(discordId=STRANGER)
        self.assertTrue(
            OrgUser.objects.filter(user=user, organization=self.org).exists()
        )

    def test_discord_role_from_interaction(self) -> None:
        event = self.members_only("discord_role")
        holder = self.outsider("role_holder", "300000000000000020")
        lacking = self.outsider("role_lacking", "300000000000000021")
        with patch(FETCH) as lookup:
            refused = handle_tentative_button(
                event.pk,
                lacking.discordId,
                "role_lacking",
                member_role_ids=[OTHER_ROLE],
                guild_id=GUILD,
            )
            admitted = handle_tentative_button(
                event.pk,
                holder.discordId,
                "role_holder",
                member_role_ids=[ROLE],
                guild_id=GUILD,
            )
        lookup.assert_not_called()
        self.assertEqual(_codes(refused), ["not_a_member"])
        self.assertFalse(OrgUser.objects.filter(user=lacking).exists())
        self.assertEqual(admitted["action"], "tentative")
        self.assertTrue(EventSignup.objects.filter(event=event, user=holder).exists())

    def test_discord_role_unknown_account_is_refused(self) -> None:
        event = self.members_only("discord_role")
        before = self.counts()
        result = handle_signup_button(
            event.pk, STRANGER, "stranger", member_role_ids=[ROLE], guild_id=GUILD
        )
        self.assertEqual(_codes(result), ["account_unknown"])
        self.assertEqual(self.counts(), before)

    def test_reaction_unknown_account_gets_reasons(self) -> None:
        event = self.members_only("org_member")
        DiscordMessageLog.objects.create(
            channel_id="1",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=event.pk,
            discord_message_id="555000222",
            success=True,
        )
        before = self.counts()
        result = handle_reaction_signup("555000222", STRANGER, attempt_id=str(uuid4()))
        self.assertFalse(result.success)
        self.assertEqual(result.detail, "signup_refused")
        self.assertEqual([r.code for r in result.reasons or []], ["account_unknown"])
        self.assertEqual(self.counts(), before)

    def test_reaction_role_holder_admitted(self) -> None:
        event = self.members_only("discord_role")
        holder = self.outsider("reaction_holder", "300000000000000030")
        DiscordMessageLog.objects.create(
            channel_id="1",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=event.pk,
            discord_message_id="555000333",
            success=True,
        )
        with patch(FETCH) as lookup:
            result = handle_reaction_signup(
                "555000333",
                holder.discordId,
                attempt_id=str(uuid4()),
                member_role_ids=[ROLE],
                guild_id=GUILD,
            )
        lookup.assert_not_called()
        self.assertTrue(result.success, result)

    def test_modal_submit_rechecks_membership(self) -> None:
        event = self.members_only("discord_role")
        holder = self.outsider("lost_role", "300000000000000040")
        OrgUser.objects.create(user=holder, organization=self.org)
        with patch(LOOKUP, return_value=GuildMemberRoles(True, frozenset())):
            result = handle_signup_modal_submit(
                event.pk, holder.discordId, values={}, game_type=event.game_type
            )
        self.assertEqual(_codes(result), ["not_a_member"])
        self.assertFalse(EventSignup.objects.filter(user=holder).exists())

    def test_follow_up_step_rechecks_membership(self) -> None:
        event = self.members_only("discord_role", game_type=GameType.DOTA2)
        holder = self.outsider("lost_role_later", "300000000000000041")
        OrgUser.objects.create(user=holder, organization=self.org)
        with patch(LOOKUP, return_value=GuildMemberRoles(True, frozenset())):
            result = handle_rank_medal_select(event.pk, holder.discordId, "legend")
        self.assertEqual(_codes(result), ["not_a_member"])
        self.assertFalse(EventSignup.objects.filter(user=holder).exists())


class MembershipFixTests(MembershipTestCase):
    def _fixes(self, mode: str, facts: MembershipFacts) -> list[dict[str, object]]:
        event = self.members_only(mode)
        reasons = resolve_result(
            EligibilityResult(tuple(membership_reasons(event, facts))), event
        ).as_dicts()
        return reasons[0]["fixes"]

    def test_guild_mode_joins_by_invite(self) -> None:
        fix = self._fixes("discord_guild", MembershipFacts(in_guild=False))[0]
        self.assertEqual(fix["kind"], "join_org")
        self.assertEqual(fix["url"], "https://discord.gg/abcDEF")

    def test_guild_mode_without_invite_shows_org_page(self) -> None:
        self.org.discord_link = "https://example.com/not-discord"
        self.org.save()
        fix = self._fixes("discord_guild", MembershipFacts(in_guild=False))[0]
        self.assertTrue(str(fix["url"]).endswith(f"/organizations/{self.org.pk}"))

    def test_role_mode_asks_for_help(self) -> None:
        kinds = [
            f["kind"]
            for f in self._fixes(
                "discord_role", MembershipFacts(in_guild=True, role_ids=frozenset())
            )
        ]
        self.assertEqual(kinds, ["contact_host"])

    def test_contact_chain_follows_join(self) -> None:
        kinds = [
            f["kind"]
            for f in self._fixes("org_member", MembershipFacts(org_member=False))
        ]
        self.assertEqual(kinds, ["join_org", "contact_host"])

    def test_unknown_account_is_told_to_log_in(self) -> None:
        kinds = [
            f["kind"]
            for f in self._fixes("org_member", MembershipFacts(account_known=False))
        ]
        self.assertEqual(kinds, ["log_in", "join_org", "contact_host"])

    def test_unverified_links_signup_post_thread(self) -> None:
        event = self.members_only("discord_guild")
        DiscordEventMsgSignup.objects.create(
            event=event,
            channel_id="444444444444444444",
            thread_id="666666666666666666",
            message_id="555555555555555555",
            has_posted=True,
        )
        reason = resolve_result(
            EligibilityResult(tuple(membership_reasons(event, MembershipFacts()))),
            event,
        ).as_dicts()[0]
        self.assertEqual(
            reason["fixes"][0]["url"],
            f"https://discord.com/channels/{GUILD}/666666666666666666/555555555555555555",
        )


class MembershipSettingsApiTests(MembershipTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api.force_authenticate(self.admin)

    def patch_event(self, event: Event, body: dict[str, object]) -> object:
        return self.api.patch(f"/api/events/{event.pk}/", body, format="json")

    def test_event_round_trip(self) -> None:
        event = self.make_event()
        resp = self.patch_event(
            event,
            {
                "membership_requirement": "discord_role",
                "membership_discord_role_ids": [ROLE, ROLE, OTHER_ROLE],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        event.refresh_from_db()
        self.assertEqual(event.membership_requirement, "discord_role")
        self.assertEqual(event.membership_discord_role_ids, [ROLE, OTHER_ROLE])

    def test_role_mode_needs_a_role(self) -> None:
        resp = self.patch_event(
            self.make_event(), {"membership_requirement": "discord_role"}
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("membership_discord_role_ids", resp.json())

    def test_role_ids_must_be_snowflakes(self) -> None:
        too_many = [str(300000000000000100 + i) for i in range(26)]
        for bad in (["abc"], "111111111111111111", ["1"], too_many):
            with self.subTest(bad=bad):
                resp = self.patch_event(
                    self.make_event(), {"membership_discord_role_ids": bad}
                )
                self.assertEqual(resp.status_code, 400, resp.content)

    def test_discord_modes_need_the_org_server(self) -> None:
        self.org.discord_server_id = None
        self.org.save()
        for mode in ("discord_guild", "discord_role"):
            with self.subTest(mode=mode):
                resp = self.patch_event(
                    self.make_event(),
                    {
                        "membership_requirement": mode,
                        "membership_discord_role_ids": [ROLE],
                    },
                )
                self.assertEqual(resp.status_code, 400, resp.content)
                self.assertIn("membership_requirement", resp.json())

    def test_unknown_mode_rejected(self) -> None:
        resp = self.patch_event(
            self.make_event(), {"membership_requirement": "friends_only"}
        )
        self.assertEqual(resp.status_code, 400, resp.content)
