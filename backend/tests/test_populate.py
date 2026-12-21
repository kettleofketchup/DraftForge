"""
Populate guard regression tests.

These tests assert invariants of the test-data populate pipeline that, if
broken, would silently invalidate Playwright auth fixtures and event-staff
permission specs.
"""

import warnings
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from django.contrib.sessions.backends.db import SessionStore
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from draft.models import Draft, DraftRound
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from events.signups.ledger import SignupActor
from events.signups.lifecycle import process_rsvp
from league.models import League
from org.conduct.constants import Outcome
from org.contributions.kinds import ContributionKind
from org.contributions.services import award_entry, set_point_value
from org.features import FeatureKey, org_has_feature, set_org_feature
from org.leadership.kinds import LeadershipKind
from org.leadership.release import released_snapshots
from org.leadership.settings import get_leadership_settings
from org.models import (
    ContributionEntry,
    ContributionPointValue,
    Organization,
    OrgSettings,
    OrgUser,
    PromoSend,
)
from org.models_conduct import AttendanceOutcome
from org.models_leadership import (
    CaptainReview,
    CaptainTrait,
    EventCaptain,
    OrgLeadershipSettings,
)
from org.models_profiles import PlayerDotaProfile
from org.models_promotion import PromoTemplate
from org.promotion.recipients import CandidateSource, candidates
from org.promotion.services import record_promo_send
from tests.data.leagues import EVENTS_LEAGUE
from tests.data.models import DynamicTournamentConfig
from tests.data.org_delete import ORG_DELETE_ORG
from tests.data.org_features import (
    FEATURES_LEAGUE,
    FEATURES_ORG,
    LOCKED_FEATURES_ORG,
    ORG_FEATURES_COMPLETED_EVENT_NAME,
    ORG_FEATURES_CONDUCT_EVENT_NAME,
    ORG_FEATURES_CONDUCT_PAST_EVENT_NAMES,
    ORG_FEATURES_ORG_LEAGUES,
    ORG_FEATURES_ORGS,
    ORG_FEATURES_PLAYERS,
    ORG_FEATURES_ROLE_USERS,
    ORG_FEATURES_SERVER_NICKNAMES,
    ORG_FEATURES_TEMPLATE_NAMES,
    ORG_FEATURES_TOURNAMENTS,
    ORG_FEATURES_UPCOMING2_EVENT_NAME,
    ORG_FEATURES_UPCOMING_EVENT_NAME,
    PRIVATE_FEATURES_ORG,
)
from tests.data.organizations import AUTH_MATRIX_ORG, EVENTS_ORG
from tests.data.tournament_discovery import (
    DISCOVERY_AWAY_ORG,
    DISCOVERY_HOME_ORG,
    DISCOVERY_OPEN_ORG,
)
from tests.data.users import (
    AUTH_MATRIX_ORG_PROMOTER_USER,
    EVENT_ADMIN_USER,
    EVENT_LEAGUE_STAFF_USER,
)
from tests.helpers.dates import aware_midnight
from tests.helpers.knocked_out_roster_fixture import (
    populate_knocked_out_roster_tournament,
)
from tests.helpers.tournament_config import (
    TEST_TOURNAMENTS,
    TestTournamentConfig,
    populate_test_tournaments,
)
from tests.populate.auth_matrix import populate_auth_matrix_data
from tests.populate.bracket import (
    populate_bracket_linking_scenario,
    populate_bracket_placement_double,
    populate_bracket_placement_single,
    populate_bracket_unset_winner_tournament,
)
from tests.populate.constants import (
    NAME_SYNC_GLOBAL_ONLY_USERNAME,
    NAME_SYNC_USERNAME,
    STEAM_FRIEND_ID_CHECK_EVENT_NAME,
    STEAM_FRIEND_ID_CHECK_FLAGGED_PK,
    STEAM_FRIEND_ID_CHECK_LEGACY_PK,
    STEAM_FRIEND_ID_CHECK_NO_ID_PK,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_USERS,
    STEAM_VERIFY_EVENT_NAME,
    STEAM_VERIFY_UNVERIFIED_FRIEND_ID,
    STEAM_VERIFY_UNVERIFIED_PK,
    STEAM_VERIFY_VERIFIED_FRIEND_ID,
    STEAM_VERIFY_VERIFIED_PK,
)
from tests.populate.demo import (
    populate_demo_shuffle_draft_tournament,
    populate_demo_snake_draft_tournament,
)
from tests.populate.events import populate_events_data
from tests.populate.org_delete import populate_org_delete
from tests.populate.org_features import (
    org_features_test_data,
    populate_org_features_data,
    reset_org_features_data,
)
from tests.populate.organizations import (
    populate_discord_name_sync_users,
    populate_organizations_and_leagues,
)
from tests.populate.shuffle_tie import populate_shuffle_tie_data
from tests.populate.tournament_discovery import populate_tournament_discovery
from tests.populate.tournaments import create_dynamic_tournament
from tests.populate.users import populate_test_auth_users, populate_users
from tests.populate.utils import delete_ledger_for_users
from tests.test_auth import login_auth_matrix_org_promoter, reset_tournament_by_key
from tests.test_org_features import (
    login_org_features,
    org_features_data,
    reset_org_features,
)
from tournament.models import Tournament
from user.steam_accounts import mark_steam_account_verified
from user.steam_verification.permissions import can_verify_steam_account


def _released_captains(event_pk: int) -> set[int]:
    released = released_snapshots(
        FEATURES_ORG.pk,
        now=timezone.now(),
        settings=get_leadership_settings(FEATURES_ORG.pk),
    )
    return set(released.filter(event_id=event_pk).values_list("captain_id", flat=True))


class EventLeagueStaffIsolationTest(TestCase):
    """Regression guard: event_league_staff must be staff of league 7 only,
    never of org 7. Used by Playwright tests to assert league-staff-only
    access on event pages.
    """

    @classmethod
    def setUpTestData(cls):
        # Run populate dependencies in order. populate_events_data creates
        # league pk=7 and is responsible for the league.staff assignment.
        populate_organizations_and_leagues(force=True)
        populate_test_auth_users(force=True)
        populate_events_data(force=True)

    def test_event_league_staff_isolation(self):
        user = CustomUser.objects.get(pk=EVENT_LEAGUE_STAFF_USER.pk)
        league = League.objects.get(pk=EVENTS_LEAGUE.pk)
        org = Organization.objects.get(pk=EVENTS_ORG.pk)

        assert user in league.staff.all(), "Should be staff of league 7"
        assert user not in org.staff.all(), "MUST NOT be staff of org 7"
        assert user not in org.admins.all(), "MUST NOT be admin of org 7"


class DiscordNameSyncPopulateTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.dtx_org, _ = populate_organizations_and_leagues(force=True)
        populate_discord_name_sync_users(force=True)

    def _assert_seeded(self) -> None:
        dragon = CustomUser.objects.nocache().get(username=NAME_SYNC_USERNAME)
        self.assertEqual(dragon.nickname, "DragonSite")
        self.assertEqual(dragon.discordNickname, "GwaihirTheWindlord")
        dragon_membership = OrgUser.objects.nocache().get(
            user=dragon, organization=self.dtx_org
        )
        self.assertEqual(dragon_membership.guild_nickname, "DragonClaw")

        global_only = CustomUser.objects.nocache().get(
            username=NAME_SYNC_GLOBAL_ONLY_USERNAME
        )
        self.assertIsNone(global_only.nickname)
        self.assertEqual(global_only.discordNickname, "WindlordGlobal")
        global_membership = OrgUser.objects.nocache().get(
            user=global_only, organization=self.dtx_org
        )
        self.assertIsNone(global_membership.guild_nickname)

        for user in (dragon, global_only):
            self.assertEqual(
                list(
                    OrgUser.objects.nocache()
                    .filter(user=user)
                    .values_list("organization_id", flat=True)
                ),
                [self.dtx_org.pk],
            )

    def test_seeds_users_with_distinct_discord_and_server_names(self) -> None:
        self._assert_seeded()

    def test_second_call_is_idempotent(self) -> None:
        users_before = CustomUser.objects.nocache().count()
        org_users_before = OrgUser.objects.nocache().count()
        populate_discord_name_sync_users(force=False)
        populate_discord_name_sync_users(force=True)
        self.assertEqual(CustomUser.objects.nocache().count(), users_before)
        self.assertEqual(OrgUser.objects.nocache().count(), org_users_before)
        self._assert_seeded()


class PopulateBuiltDraftsAreUntimedTest(TestCase):
    @classmethod
    @override_settings(DISCORD_BOT_TOKEN=None, DEBUG=True)
    def setUpTestData(cls):
        populate_organizations_and_leagues(force=True)
        populate_users(force=True)
        populate_test_auth_users(force=True)
        populate_test_tournaments(force=True)
        populate_shuffle_tie_data(force=True)
        populate_demo_snake_draft_tournament(force=True)
        populate_demo_shuffle_draft_tournament(force=True)

    def test_every_populate_draft_without_opt_in_is_drafting_and_unarmed(self):
        checked = 0
        for draft in Draft.objects.select_related("tournament").all():
            if (
                not draft.draft_rounds.exists()
                or draft.tournament.get_draft_options().timer_enabled
            ):
                continue
            checked += 1
            finished = not draft.draft_rounds.filter(choice__isnull=True).exists()
            expected = "completed" if finished else "drafting"
            self.assertEqual(draft.state, expected, draft.tournament.name)
            self.assertFalse(
                DraftRound.objects.filter(
                    draft=draft, started_at__isnull=False
                ).exists(),
                draft.tournament.name,
            )
        self.assertGreaterEqual(checked, 6)


TIMER_KEYS: list[str] = [
    "draft_timer_ready",
    "draft_timer_countdown",
    "draft_timer_skip",
    "draft_timer_pause",
    "shuffle_timer_skip",
]


class PopulateTimerLobbiesTest(TestCase):
    @classmethod
    @override_settings(DISCORD_BOT_TOKEN=None, DEBUG=True)
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        populate_users(force=True)
        populate_test_auth_users(force=True)
        populate_test_tournaments(force=True)
        populate_shuffle_tie_data(force=True)
        populate_demo_snake_draft_tournament(force=True)
        populate_demo_shuffle_draft_tournament(force=True)

    def test_only_the_five_timer_lobbies_are_pending_with_rounds(self) -> None:
        names = sorted(
            Draft.objects.filter(state="pending", draft_rounds__isnull=False)
            .distinct()
            .values_list("tournament__name", flat=True)
        )
        expected = sorted(c.name for c in TEST_TOURNAMENTS if c.key in TIMER_KEYS)
        self.assertEqual(len(expected), 5)
        self.assertEqual(names, expected)

    @override_settings(DEBUG=True)
    def test_reset_tournament_by_key_rebuilds_each_timer_lobby(self) -> None:
        factory = APIRequestFactory()
        for key in TIMER_KEYS:
            config = next(c for c in TEST_TOURNAMENTS if c.key == key)
            response = reset_tournament_by_key(
                factory.post(f"/api/tests/reset-tournament/{key}/"), key
            )
            self.assertEqual(response.status_code, 200, key)
            draft = Draft.objects.get(tournament__name=config.name)
            self.assertEqual(draft.state, "pending", key)
            opts = draft.tournament.get_draft_options(fresh=True)
            self.assertEqual(
                (opts.timer_enabled, opts.grace_time_ms, opts.reserve_time_ms),
                (True, config.grace_time_ms, config.reserve_time_ms),
                key,
            )


def _upcoming(org_pk: int = FEATURES_ORG.pk) -> Event:
    return Event.objects.nocache().get(
        organization_id=org_pk, name=ORG_FEATURES_UPCOMING_EVENT_NAME
    )


class OrgFeaturesDiscoveryCoexistTest(TestCase):
    """Both steps seed explicit org/league pks; neither may overwrite the other."""

    def _assert_both_present(self) -> None:
        orgs = dict(
            Organization.objects.nocache()
            .filter(pk__in=[*range(30, 33), *(o.pk for o in ORG_FEATURES_ORGS)])
            .values_list("pk", "name")
        )
        self.assertEqual(
            {pk: orgs.get(pk) for pk in (30, 31, 32)},
            {
                30: DISCOVERY_HOME_ORG.name,
                31: DISCOVERY_AWAY_ORG.name,
                32: DISCOVERY_OPEN_ORG.name,
            },
        )
        self.assertEqual(
            {o.pk: orgs.get(o.pk) for o in ORG_FEATURES_ORGS},
            {o.pk: o.name for o in ORG_FEATURES_ORGS},
        )
        for _, league in ORG_FEATURES_ORG_LEAGUES:
            self.assertEqual(
                League.objects.nocache().get(pk=league.pk).name, league.name
            )

    def test_discovery_after_org_features(self) -> None:
        populate_org_features_data(force=True)
        populate_tournament_discovery(force=True)
        self._assert_both_present()

    def test_org_features_after_discovery(self) -> None:
        populate_tournament_discovery(force=True)
        populate_org_features_data(force=True)
        self._assert_both_present()


class OrgFeaturesPopulateTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_org_features_data(force=True)

    def test_switches_match_the_seeded_state(self) -> None:
        for org_pk, unlocked in (
            (FEATURES_ORG.pk, True),
            (LOCKED_FEATURES_ORG.pk, False),
            (PRIVATE_FEATURES_ORG.pk, True),
        ):
            for key in FeatureKey:
                self.assertEqual(org_has_feature(org_pk, key), unlocked, (org_pk, key))
        privacy = dict(
            Organization.objects.filter(
                pk__in=[
                    FEATURES_ORG.pk,
                    LOCKED_FEATURES_ORG.pk,
                    PRIVATE_FEATURES_ORG.pk,
                ]
            ).values_list("pk", "members_private")
        )
        self.assertEqual(
            privacy,
            {
                FEATURES_ORG.pk: False,
                LOCKED_FEATURES_ORG.pk: False,
                PRIVATE_FEATURES_ORG.pk: True,
            },
        )

    def test_roles(self) -> None:
        org = Organization.objects.get(pk=FEATURES_ORG.pk)
        roles = ORG_FEATURES_ROLE_USERS
        self.assertEqual(org.owner_id, roles["owner"].pk)
        self.assertIn(roles["admin"].pk, org.admins.values_list("pk", flat=True))
        self.assertIn(roles["staff"].pk, org.staff.values_list("pk", flat=True))
        self.assertEqual(
            set(org.promoters.values_list("pk", flat=True)),
            {roles["promoter"].pk, roles["sync_staff"].pk},
        )
        self.assertTrue(
            OrgUser.objects.filter(
                organization=org, user_id=roles["member"].pk
            ).exists()
        )
        self.assertFalse(
            OrgUser.objects.filter(
                organization=org, user_id=roles["outsider"].pk
            ).exists()
        )
        locked = Organization.objects.get(pk=LOCKED_FEATURES_ORG.pk)
        self.assertIn(
            roles["locked_admin"].pk, locked.admins.values_list("pk", flat=True)
        )
        private = Organization.objects.get(pk=PRIVATE_FEATURES_ORG.pk)
        self.assertTrue(
            OrgUser.objects.filter(
                organization=private, user_id=roles["private_member"].pk
            ).exists()
        )

    def test_server_nicknames_are_per_org(self) -> None:
        nicknames = dict(
            OrgUser.objects.nocache()
            .filter(user_id=ORG_FEATURES_PLAYERS[0].pk)
            .values_list("organization_id", "guild_nickname")
        )
        self.assertEqual(
            nicknames,
            {
                FEATURES_ORG.pk: ORG_FEATURES_SERVER_NICKNAMES[
                    (FEATURES_ORG.pk, ORG_FEATURES_PLAYERS[0].pk)
                ],
                LOCKED_FEATURES_ORG.pk: None,
                PRIVATE_FEATURES_ORG.pk: None,
            },
        )

    def test_upcoming_event_pool_has_candidates(self) -> None:
        promoter = CustomUser.objects.get(pk=ORG_FEATURES_ROLE_USERS["promoter"].pk)
        org = Organization.objects.get(pk=FEATURES_ORG.pk)
        rows = candidates(
            org, _upcoming(), n=3, sender=promoter, source=CandidateSource.RECENT
        )
        self.assertGreaterEqual(len(rows), 5)
        self.assertTrue(all(r["discordId"] for r in rows))

    def test_leadership_seed(self) -> None:
        data = reset_org_features_data()
        leadership = data["leadership"]
        self.assertEqual(leadership["pending_rater_role"], "promoter")
        snaps = {
            s.captain_id: s
            for s in EventCaptain.objects.nocache().filter(
                event_id=leadership["event_pk"]
            )
        }
        released_pk = leadership["released_captain_org_user_pk"]
        open_pk = leadership["open_captain_org_user_pk"]
        staff_pk = leadership["staff_captain_org_user_pk"]
        self.assertEqual(set(snaps), {released_pk, open_pk, staff_pk})
        now = timezone.now()
        self.assertLess(snaps[released_pk].window_closes_at, now)
        self.assertLess(snaps[staff_pk].window_closes_at, now)
        self.assertEqual(
            OrgUser.objects.nocache().get(pk=staff_pk).user_id,
            ORG_FEATURES_ROLE_USERS["staff"].pk,
        )
        self.assertEqual(
            CaptainReview.objects.nocache()
            .filter(event_captain=snaps[staff_pk], voided_at__isnull=True)
            .count(),
            3,
        )
        self.assertGreater(snaps[open_pk].window_closes_at, now)
        self.assertEqual(
            CaptainReview.objects.nocache()
            .filter(event_captain=snaps[released_pk], voided_at__isnull=True)
            .count(),
            3,
        )
        self.assertEqual(
            CaptainReview.objects.nocache()
            .filter(event_captain=snaps[open_pk], voided_at__isnull=True)
            .count(),
            1,
        )
        ledger = ContributionEntry.objects.nocache().filter(
            event_id=leadership["event_pk"], track="leadership"
        )
        self.assertEqual(
            ledger.get(
                org_user_id=released_pk, kind=LeadershipKind.CAPTAIN_RATING
            ).points,
            8,
        )
        self.assertFalse(
            ledger.filter(
                org_user_id=open_pk, kind=LeadershipKind.CAPTAIN_RATING
            ).exists()
        )
        kinds = set(ledger.values_list("org_user_id", "kind"))
        for row in (
            (released_pk, LeadershipKind.CAPTAINED.value),
            (released_pk, LeadershipKind.PLACEMENT_1.value),
            (open_pk, LeadershipKind.CAPTAINED.value),
            (open_pk, LeadershipKind.PLACEMENT_2.value),
        ):
            self.assertIn(row, kinds)
        promoter = OrgUser.objects.nocache().get(
            organization_id=FEATURES_ORG.pk,
            user_id=ORG_FEATURES_ROLE_USERS["promoter"].pk,
        )
        self.assertIn(promoter, snaps[open_pk].teammates.all())
        self.assertFalse(
            CaptainReview.objects.nocache()
            .filter(event_captain=snaps[open_pk], rater=promoter)
            .exists()
        )
        self.assertEqual(
            OrgUser.objects.nocache().get(pk=released_pk).user_id,
            ORG_FEATURES_ROLE_USERS["member"].pk,
        )

        counts = (
            EventCaptain.objects.nocache().count(),
            CaptainReview.objects.nocache().count(),
            CaptainTrait.objects.nocache()
            .filter(organization_id=FEATURES_ORG.pk)
            .count(),
            ContributionEntry.objects.nocache().filter(track="leadership").count(),
        )
        reset_org_features_data()
        self.assertEqual(
            (
                EventCaptain.objects.nocache().count(),
                CaptainReview.objects.nocache().count(),
                CaptainTrait.objects.nocache()
                .filter(organization_id=FEATURES_ORG.pk)
                .count(),
                ContributionEntry.objects.nocache().filter(track="leadership").count(),
            ),
            counts,
        )

    def test_reset_release_gate_leaves_pending(self) -> None:
        data = reset_org_features_data(release_gate=True)
        leadership = data["leadership"]
        row = OrgLeadershipSettings.objects.nocache().get(
            organization_id=FEATURES_ORG.pk
        )
        self.assertTrue(row.require_staff_release)
        self.assertIsNone(row.auto_release_after_hours)
        closed = EventCaptain.objects.nocache().filter(
            event_id=leadership["event_pk"],
            captain_id__in=[
                leadership["released_captain_org_user_pk"],
                leadership["staff_captain_org_user_pk"],
            ],
        )
        self.assertEqual(closed.count(), 2)
        self.assertTrue(all(s.released_at is None for s in closed))
        self.assertTrue(all(s.released_by_id is None for s in closed))
        self.assertEqual(_released_captains(leadership["event_pk"]), set())

        reset_org_features_data()
        self.assertFalse(
            OrgLeadershipSettings.objects.nocache()
            .filter(organization_id=FEATURES_ORG.pk)
            .exists()
        )
        data = org_features_test_data()["leadership"]
        self.assertEqual(
            _released_captains(data["event_pk"]),
            {
                data["released_captain_org_user_pk"],
                data["staff_captain_org_user_pk"],
            },
        )

    def test_conduct_seeded(self) -> None:
        data = reset_org_features_data()
        conduct = data["conduct"]
        counted = AttendanceOutcome.objects.nocache().counted()
        self.assertTrue(conduct["ranked_org_user_pks"])
        for org_user_pk in conduct["ranked_org_user_pks"]:
            self.assertGreaterEqual(
                counted.filter(org_user_id=org_user_pk).count(), 3, org_user_pk
            )
        self.assertEqual(
            counted.filter(org_user_id=conduct["new_member_org_user_pk"]).count(), 1
        )
        member_org_user_pk = (
            OrgUser.objects.nocache()
            .get(
                user_id=ORG_FEATURES_ROLE_USERS["member"].pk,
                organization_id=FEATURES_ORG.pk,
            )
            .pk
        )
        self.assertIn(member_org_user_pk, conduct["ranked_org_user_pks"])

        completed = Event.objects.nocache().get(
            organization_id=FEATURES_ORG.pk, name=ORG_FEATURES_COMPLETED_EVENT_NAME
        )
        self.assertIsNotNone(completed.conduct_finalized_at)
        rows = AttendanceOutcome.objects.nocache().filter(event=completed)
        self.assertTrue(all(r.finalized_at is not None for r in rows))
        kinds = list(rows.values_list("outcome", flat=True))
        for outcome in (
            Outcome.ATTENDED,
            Outcome.NO_SHOW,
            Outcome.LATE_CANCEL,
            Outcome.EXCUSED,
        ):
            self.assertIn(outcome.value, kinds, outcome)
        self.assertEqual(
            rows.get(org_user_id=conduct["completed_event_member_org_user_pk"]).outcome,
            Outcome.ATTENDED,
        )

        for name in ORG_FEATURES_CONDUCT_PAST_EVENT_NAMES:
            past = Event.objects.nocache().get(
                organization_id=FEATURES_ORG.pk, name=name
            )
            self.assertEqual(past.state, EventState.COMPLETED)
            self.assertIsNotNone(past.conduct_finalized_at)

        forecast_event = Event.objects.nocache().get(
            organization_id=FEATURES_ORG.pk, name=ORG_FEATURES_CONDUCT_EVENT_NAME
        )
        self.assertEqual(data["events"]["conduct_upcoming"]["pk"], forecast_event.pk)
        self.assertEqual(forecast_event.state, EventState.SIGNUPS_OPEN)
        self.assertEqual(
            EventSignup.objects.nocache()
            .filter(event=forecast_event, status=SignupStatus.APPROVED)
            .count(),
            6,
        )
        for name in (
            ORG_FEATURES_UPCOMING_EVENT_NAME,
            ORG_FEATURES_UPCOMING2_EVENT_NAME,
        ):
            self.assertFalse(
                EventSignup.objects.nocache()
                .filter(event__organization_id=FEATURES_ORG.pk, event__name=name)
                .exists(),
                name,
            )

        self.assertFalse(
            AttendanceOutcome.objects.nocache()
            .filter(organization_id=LOCKED_FEATURES_ORG.pk)
            .exists()
        )
        self.assertFalse(org_has_feature(LOCKED_FEATURES_ORG.pk, FeatureKey.CONDUCT))

    def test_completed_event_has_staff_and_ledger(self) -> None:
        event = Event.objects.nocache().get(
            organization_id=FEATURES_ORG.pk, name=ORG_FEATURES_COMPLETED_EVENT_NAME
        )
        self.assertEqual(event.state, EventState.COMPLETED)
        self.assertEqual(event.host_id, ORG_FEATURES_ROLE_USERS["staff"].pk)
        self.assertEqual(
            list(event.helpers.values_list("pk", flat=True)),
            [ORG_FEATURES_ROLE_USERS["promoter"].pk],
        )
        self.assertIsNotNone(event.contributions_awarded_at)
        kinds = set(
            ContributionEntry.objects.nocache()
            .filter(event=event)
            .values_list("org_user__user_id", "kind")
        )
        self.assertEqual(
            kinds,
            {
                (
                    ORG_FEATURES_ROLE_USERS["staff"].pk,
                    ContributionKind.EVENT_HOST.value,
                ),
                (
                    ORG_FEATURES_ROLE_USERS["promoter"].pk,
                    ContributionKind.EVENT_HELPER.value,
                ),
            },
        )

    def test_private_org_has_member_ledger_rows(self) -> None:
        users = set(
            ContributionEntry.objects.nocache()
            .filter(organization_id=PRIVATE_FEATURES_ORG.pk)
            .values_list("org_user__user_id", flat=True)
        )
        self.assertIn(ORG_FEATURES_ROLE_USERS["private_member"].pk, users)
        self.assertGreaterEqual(len(users), 2)

    def test_templates(self) -> None:
        for org_pk in (FEATURES_ORG.pk, PRIVATE_FEATURES_ORG.pk):
            names = list(
                PromoTemplate.objects.filter(organization_id=org_pk)
                .order_by("name")
                .values_list("name", flat=True)
            )
            self.assertEqual(names, sorted(ORG_FEATURES_TEMPLATE_NAMES), org_pk)
        self.assertFalse(
            PromoTemplate.objects.filter(
                organization_id=LOCKED_FEATURES_ORG.pk
            ).exists()
        )

    def test_players_have_unique_discord_ids(self) -> None:
        ids = list(
            CustomUser.objects.filter(
                pk__in=[p.pk for p in ORG_FEATURES_PLAYERS]
            ).values_list("discordId", flat=True)
        )
        self.assertEqual(len(ids), 10)
        self.assertEqual(len(set(ids)), 10)
        self.assertTrue(all(ids))

    def test_reset_restores_the_seeded_state(self) -> None:
        org = Organization.objects.get(pk=FEATURES_ORG.pk)
        promoter = CustomUser.objects.get(pk=ORG_FEATURES_ROLE_USERS["promoter"].pk)
        admin = CustomUser.objects.get(pk=ORG_FEATURES_ROLE_USERS["admin"].pk)
        event = _upcoming()
        recipient = CustomUser.objects.get(
            pk=candidates(
                org, event, n=3, sender=promoter, source=CandidateSource.RECENT
            )[0]["user_pk"]
        )
        record_promo_send(
            sender=promoter, event=event, recipient=recipient, template=None, text="hi"
        )
        set_point_value(
            org, ContributionKind.PROMO_MESSAGE, 3, actor=admin, apply_to_past=True
        )
        set_org_feature(org, FeatureKey.PROMOTION, enabled=False, actor=admin)
        org.promoters.clear()
        PromoTemplate.objects.filter(organization=org).delete()
        outsider = CustomUser.objects.get(pk=ORG_FEATURES_ROLE_USERS["outsider"].pk)
        OrgUser.objects.create(user=outsider, organization=org)
        member_org_user_pk = (
            OrgUser.objects.nocache()
            .get(user_id=ORG_FEATURES_ROLE_USERS["member"].pk, organization=org)
            .pk
        )
        seeded_pk, _, _, seeded_players = ORG_FEATURES_TOURNAMENTS[0]
        seeded = Tournament.objects.get(pk=seeded_pk)
        seeded.users.add(outsider)
        Tournament.objects.filter(pk=seeded_pk).update(state="in_progress")
        stray = Tournament.objects.create(
            name="Stray",
            league_id=FEATURES_LEAGUE.pk,
            date_played=timezone.now() - timedelta(days=1),
            state="past",
        )
        Organization.objects.filter(pk=org.pk).update(timezone="Not/AZone", name="X")

        data = reset_org_features_data()

        self.assertFalse(PromoSend.objects.filter(organization=org).exists())
        self.assertFalse(
            ContributionPointValue.objects.filter(organization=org).exists()
        )
        self.assertTrue(org_has_feature(org, FeatureKey.PROMOTION))
        self.assertEqual(
            set(org.promoters.values_list("pk", flat=True)),
            {promoter.pk, ORG_FEATURES_ROLE_USERS["sync_staff"].pk},
        )
        self.assertEqual(PromoTemplate.objects.filter(organization=org).count(), 2)
        self.assertFalse(Event.objects.filter(pk=event.pk).exists())
        self.assertEqual(data["events"]["upcoming"]["pk"], _upcoming().pk)
        self.assertFalse(
            ContributionEntry.objects.nocache()
            .filter(organization=org, kind=ContributionKind.PROMO_MESSAGE)
            .exists()
        )
        self.assertEqual(
            ContributionEntry.objects.nocache()
            .filter(organization=org, track="contribution")
            .count(),
            2,
        )
        self.assertFalse(
            OrgUser.objects.nocache().filter(user=outsider, organization=org).exists()
        )
        self.assertTrue(
            OrgUser.objects.nocache()
            .filter(
                pk=member_org_user_pk,
                user_id=ORG_FEATURES_ROLE_USERS["member"].pk,
                organization=org,
            )
            .exists()
        )
        self.assertFalse(Tournament.objects.nocache().filter(pk=stray.pk).exists())
        seeded = Tournament.objects.nocache().get(pk=seeded_pk)
        self.assertEqual(seeded.state, "past")
        self.assertEqual(
            set(seeded.users.values_list("pk", flat=True)),
            {p.pk for p in seeded_players},
        )
        self.assertEqual(
            Tournament.objects.nocache().filter(league_id=FEATURES_LEAGUE.pk).count(),
            len(ORG_FEATURES_TOURNAMENTS) + 1,
        )
        org = Organization.objects.nocache().get(pk=org.pk)
        self.assertEqual(org.timezone, FEATURES_ORG.timezone)
        self.assertEqual(org.name, FEATURES_ORG.name)

    def test_reset_deletes_org_settings_rows(self) -> None:
        for org_data in ORG_FEATURES_ORGS:
            OrgSettings.objects.create(
                organization_id=org_data.pk,
                staff_override_policy=OrgSettings.StaffOverridePolicy.CONFIRM,
                staff_override_warning_codes=[],
            )

        reset_org_features_data()

        self.assertFalse(
            OrgSettings.objects.nocache()
            .filter(organization_id__in=[o.pk for o in ORG_FEATURES_ORGS])
            .exists()
        )


class ForceRepopulateWithLedgerRowsTest(TestCase):
    def test_force_repopulate_with_ledger_rows(self) -> None:
        for _ in range(2):
            populate_org_delete(force=True)
            populate_org_features_data(force=True)
        self.assertEqual(
            ContributionEntry.objects.nocache()
            .filter(organization_id=ORG_DELETE_ORG.pk)
            .count(),
            2,
        )
        self.assertTrue(
            ContributionEntry.objects.nocache()
            .filter(organization_id=FEATURES_ORG.pk)
            .exists()
        )

    def test_delete_ledger_for_users_lets_a_user_with_points_go(self) -> None:
        populate_org_features_data(force=True)
        player = CustomUser.objects.get(pk=ORG_FEATURES_PLAYERS[0].pk)
        org = Organization.objects.get(pk=FEATURES_ORG.pk)
        award_entry(
            org=org,
            user=player,
            kind=ContributionKind.MANUAL,
            points=4,
            occurred_at=timezone.now(),
        )
        delete_ledger_for_users([player.pk])
        player.delete()
        self.assertFalse(CustomUser.objects.filter(pk=player.pk).exists())


@override_settings(DEBUG=True)
class OrgFeaturesEndpointsTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_org_features_data(force=True)

    def setUp(self) -> None:
        self.factory = APIRequestFactory()

    def _login(self, role: str) -> int:
        request = self.factory.post(f"/api/tests/login-org-features/{role}/")
        request.session = SessionStore()
        return login_org_features(request, role).status_code

    def test_every_role_logs_in(self) -> None:
        for role in ORG_FEATURES_ROLE_USERS:
            self.assertEqual(self._login(role), 200, role)

    def test_unknown_role_is_rejected(self) -> None:
        self.assertEqual(self._login("nobody"), 400)

    def test_data_lists_orgs_users_events_templates(self) -> None:
        body = org_features_data(self.factory.get("/api/tests/org-features/data/")).data
        self.assertEqual(
            {key: value["pk"] for key, value in body["orgs"].items()},
            {
                "features": FEATURES_ORG.pk,
                "locked": LOCKED_FEATURES_ORG.pk,
                "private": PRIVATE_FEATURES_ORG.pk,
            },
        )
        self.assertEqual(set(body["users"]), set(ORG_FEATURES_ROLE_USERS))
        self.assertEqual(
            set(body["events"]),
            {"upcoming", "upcoming2", "completed", "conduct_upcoming"},
        )
        self.assertEqual(body["events"]["upcoming"]["pk"], _upcoming().pk)
        self.assertEqual(len(body["templates"]), 4)

    def test_reset_returns_fresh_events(self) -> None:
        before = _upcoming().pk
        response = reset_org_features(
            self.factory.post("/api/tests/org-features/reset/")
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data["events"]["upcoming"]["pk"], before)

    def test_data_lists_leadership_captains(self) -> None:
        body = org_features_data(self.factory.get("/api/tests/org-features/data/")).data
        leadership = body["leadership"]
        captains = {
            OrgUser.objects.get(pk=leadership[key]).user_id
            for key in (
                "released_captain_org_user_pk",
                "open_captain_org_user_pk",
                "staff_captain_org_user_pk",
            )
        }
        self.assertEqual(len(captains), 3)
        self.assertEqual(
            OrgUser.objects.get(pk=leadership["released_captain_org_user_pk"]).user_id,
            ORG_FEATURES_ROLE_USERS["member"].pk,
        )
        self.assertEqual(
            OrgUser.objects.get(pk=leadership["staff_captain_org_user_pk"]).user_id,
            ORG_FEATURES_ROLE_USERS["staff"].pk,
        )

    def _gate_row(self) -> OrgLeadershipSettings | None:
        return (
            OrgLeadershipSettings.objects.nocache()
            .filter(organization_id=FEATURES_ORG.pk)
            .first()
        )

    def test_reset_release_gate_body(self) -> None:
        response = reset_org_features(
            self.factory.post(
                "/api/tests/org-features/reset/",
                {"release_gate": True},
                format="json",
            )
        )
        self.assertEqual(response.status_code, 200)
        row = self._gate_row()
        assert row is not None
        self.assertTrue(row.require_staff_release)

        response = reset_org_features(
            self.factory.post("/api/tests/org-features/reset/")
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._gate_row())

    def test_reset_rejects_non_bool_release_gate(self) -> None:
        response = reset_org_features(
            self.factory.post(
                "/api/tests/org-features/reset/",
                {"release_gate": "yes"},
                format="json",
            )
        )
        self.assertEqual(response.status_code, 400)

    def test_reset_captain_feedback_private_flag(self) -> None:
        response = reset_org_features(
            self.factory.post(
                "/api/tests/org-features/reset/",
                {"captain_feedback_private": True, "release_gate": True},
                format="json",
            )
        )
        self.assertEqual(response.status_code, 200)
        row = self._gate_row()
        assert row is not None
        self.assertFalse(row.captain_feedback_visible)
        self.assertTrue(row.require_staff_release)
        self.assertFalse(row.review_dms_enabled)

        response = reset_org_features(
            self.factory.post(
                "/api/tests/org-features/reset/",
                {"captain_feedback_private": True},
                format="json",
            )
        )
        self.assertEqual(response.status_code, 200)
        row = self._gate_row()
        assert row is not None
        self.assertFalse(row.captain_feedback_visible)
        self.assertFalse(row.require_staff_release)

        response = reset_org_features(
            self.factory.post("/api/tests/org-features/reset/")
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._gate_row())

    def test_reset_rejects_non_bool_captain_feedback_private(self) -> None:
        response = reset_org_features(
            self.factory.post(
                "/api/tests/org-features/reset/",
                {"captain_feedback_private": "yes"},
                format="json",
            )
        )
        self.assertEqual(response.status_code, 400)


@override_settings(DEBUG=True)
class AuthMatrixPromoterTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        populate_test_auth_users(force=True)
        populate_auth_matrix_data(force=True)

    def _org(self) -> Organization:
        return Organization.objects.get(pk=AUTH_MATRIX_ORG.pk)

    def test_promoter_is_wired_into_auth_matrix_org(self) -> None:
        org = self._org()
        self.assertTrue(
            org.promoters.filter(pk=AUTH_MATRIX_ORG_PROMOTER_USER.pk).exists()
        )
        self.assertTrue(
            OrgUser.objects.filter(
                user_id=AUTH_MATRIX_ORG_PROMOTER_USER.pk, organization=org
            ).exists()
        )

    def test_auth_matrix_org_keeps_promotion_locked(self) -> None:
        self.assertFalse(org_has_feature(self._org(), FeatureKey.PROMOTION))

    def test_promoter_login_restores_membership(self) -> None:
        org = self._org()
        org.promoters.clear()
        OrgUser.objects.filter(
            user_id=AUTH_MATRIX_ORG_PROMOTER_USER.pk, organization=org
        ).delete()
        request = APIRequestFactory().post("/api/tests/login-auth-matrix-org-promoter/")
        request.session = SessionStore()
        self.assertEqual(login_auth_matrix_org_promoter(request).status_code, 200)
        self.assertTrue(
            org.promoters.filter(pk=AUTH_MATRIX_ORG_PROMOTER_USER.pk).exists()
        )
        self.assertTrue(
            OrgUser.objects.filter(
                user_id=AUTH_MATRIX_ORG_PROMOTER_USER.pk, organization=org
            ).exists()
        )


class SteamVerificationPopulateTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        populate_test_auth_users(force=True)
        populate_events_data(force=True)

    def _event(self) -> Event:
        return Event.objects.get(
            organization_id=EVENTS_ORG.pk, name=STEAM_VERIFY_EVENT_NAME
        )

    def test_steam_verification_fixtures(self) -> None:
        unverified = CustomUser.objects.get(pk=STEAM_VERIFY_UNVERIFIED_PK)
        self.assertEqual(unverified.steam_account_id, STEAM_VERIFY_UNVERIFIED_FRIEND_ID)
        self.assertFalse(unverified.steam_account_verified)
        self.assertIsNone(unverified.steam_account_verified_org_id)
        signup = EventSignup.objects.get(event=self._event(), user=unverified)
        self.assertTrue(signup.self_made)
        self.assertEqual(signup.status, SignupStatus.RSVP)

        verified = CustomUser.objects.get(pk=STEAM_VERIFY_VERIFIED_PK)
        self.assertEqual(verified.steam_account_id, STEAM_VERIFY_VERIFIED_FRIEND_ID)
        self.assertTrue(verified.steam_account_verified)
        self.assertEqual(verified.steam_account_verified_org_id, EVENTS_ORG.pk)
        self.assertEqual(verified.steam_account_verified_by_id, EVENT_ADMIN_USER.pk)
        self.assertTrue(
            OrgUser.objects.filter(
                user=verified, organization_id=EVENTS_ORG.pk
            ).exists()
        )

    def test_event_admin_may_verify_the_unverified_member(self) -> None:
        admin = CustomUser.objects.get(pk=EVENT_ADMIN_USER.pk)
        unverified = CustomUser.objects.get(pk=STEAM_VERIFY_UNVERIFIED_PK)
        grant = can_verify_steam_account(admin, unverified)
        self.assertIsNotNone(grant)
        assert grant is not None
        self.assertEqual(grant.org_id, EVENTS_ORG.pk)

    def test_repopulate_resets_the_unverified_member(self) -> None:
        admin = CustomUser.objects.get(pk=EVENT_ADMIN_USER.pk)
        unverified = CustomUser.objects.get(pk=STEAM_VERIFY_UNVERIFIED_PK)
        self.assertTrue(
            mark_steam_account_verified(unverified, admin, org_id=EVENTS_ORG.pk)
        )
        populate_events_data(force=True)
        unverified = CustomUser.objects.get(pk=STEAM_VERIFY_UNVERIFIED_PK)
        self.assertFalse(unverified.steam_account_verified)
        self.assertEqual(
            EventSignup.objects.filter(event=self._event(), user=unverified).count(), 1
        )
        self.assertTrue(
            CustomUser.objects.get(pk=STEAM_VERIFY_VERIFIED_PK).steam_account_verified
        )


class SteamFriendIdCheckPopulateTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        populate_test_auth_users(force=True)
        populate_events_data(force=True)

    def _event(self) -> Event:
        return Event.objects.get(
            organization_id=EVENTS_ORG.pk, name=STEAM_FRIEND_ID_CHECK_EVENT_NAME
        )

    def test_event_requires_friend_id_and_auto_approves(self) -> None:
        event = self._event()
        self.assertTrue(event.require_steam_id)
        self.assertTrue(event.auto_approve)
        self.assertTrue(event.allow_user_signups)
        self.assertEqual(event.state, EventState.SIGNUPS_OPEN)

    def test_users_match_their_populate_state(self) -> None:
        event = self._event()
        for pk, state in STEAM_FRIEND_ID_CHECK_USERS.items():
            with self.subTest(pk=pk):
                user = CustomUser.objects.get(pk=pk)
                self.assertEqual(user.username, state.username)
                self.assertEqual(user.steam_account_id, state.friend_id)
                self.assertFalse(user.steam_account_verified)
                self.assertIsNone(user.steam_account_exists_checked_at)
                self.assertIsNone(user.steam_account_lookup_failed_at)
                self.assertEqual(
                    user.steam_account_not_found_at is not None, state.not_found
                )
                org_user = OrgUser.objects.get(user=user, organization_id=EVENTS_ORG.pk)
                self.assertTrue(
                    PlayerDotaProfile.objects.filter(org_user=org_user).exists()
                )
                signups = EventSignup.objects.filter(event=event, user=user)
                self.assertEqual(signups.count(), 1 if state.signed_up else 0)
        self.assertIsNone(
            CustomUser.objects.get(pk=STEAM_FRIEND_ID_CHECK_NO_ID_PK).steam_account_id
        )
        self.assertTrue(
            CustomUser.objects.get(
                pk=STEAM_FRIEND_ID_CHECK_FLAGGED_PK
            ).steam_account_not_found
        )
        legacy = EventSignup.objects.get(
            event=event, user_id=STEAM_FRIEND_ID_CHECK_LEGACY_PK
        )
        self.assertTrue(legacy.self_made)
        self.assertEqual(legacy.status, SignupStatus.APPROVED)

    def test_replacement_ids_are_distinct_and_unused(self) -> None:
        replacements = [
            state.replacement_friend_id
            for state in STEAM_FRIEND_ID_CHECK_USERS.values()
            if state.replacement_friend_id is not None
        ]
        self.assertEqual(len(replacements), len(set(replacements)))
        self.assertFalse(
            CustomUser.objects.filter(steam_account_id__in=replacements).exists()
        )

    def test_repopulate_restores_mutated_users(self) -> None:
        event = self._event()
        unchecked = CustomUser.objects.get(pk=STEAM_FRIEND_ID_CHECK_UNCHECKED_PK)
        unchecked.steam_account_id = (
            STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID
        )
        unchecked.steam_account_exists_checked_at = timezone.now()
        unchecked.save()
        process_rsvp(event, unchecked, actor=SignupActor.system())
        flagged = CustomUser.objects.get(pk=STEAM_FRIEND_ID_CHECK_FLAGGED_PK)
        flagged.steam_account_not_found_at = None
        flagged.save(update_fields=["steam_account_not_found_at"])

        populate_events_data(force=True)

        unchecked = CustomUser.objects.get(pk=STEAM_FRIEND_ID_CHECK_UNCHECKED_PK)
        self.assertEqual(
            unchecked.steam_account_id, STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID
        )
        self.assertIsNone(unchecked.steam_account_exists_checked_at)
        self.assertFalse(
            EventSignup.objects.filter(event=event, user=unchecked).exists()
        )
        self.assertTrue(
            CustomUser.objects.get(
                pk=STEAM_FRIEND_ID_CHECK_FLAGGED_PK
            ).steam_account_not_found
        )


class DynamicTournamentDateTest(TestCase):
    """create_dynamic_tournament stores an aware midnight on the picked date."""

    users: list[CustomUser]

    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        cls.users = [
            CustomUser.objects.create(username=f"dyn_date_user_{i}") for i in range(2)
        ]

    def _create(self, pk: int, day_offset: int) -> Tournament:
        config = DynamicTournamentConfig(
            pk=pk, name=f"Dynamic Date {pk}", user_count=2, team_count=0
        )
        with (
            patch("tests.populate.tournaments.random.randint", return_value=day_offset),
            patch("tests.populate.tournaments.date", wraps=date) as fixture_date,
            warnings.catch_warnings(),
        ):
            warnings.filterwarnings(
                "error",
                message=".*received a naive datetime.*",
                category=RuntimeWarning,
            )
            fixture_date.today.return_value = date(2026, 6, 15)
            tournament = create_dynamic_tournament(config, candidate_users=self.users)
        assert tournament is not None
        assert timezone.is_aware(tournament.date_played)
        tournament.refresh_from_db()
        return tournament

    def test_past_date_is_aware_midnight(self) -> None:
        expected = date(2026, 6, 12)
        tournament = self._create(990001, -3)

        assert timezone.is_aware(tournament.date_played)
        assert tournament.date_played == timezone.make_aware(
            datetime.combine(expected, time.min)
        )
        assert tournament.state == "past"

    def test_today_is_in_progress(self) -> None:
        tournament = self._create(990002, 0)

        assert timezone.is_aware(tournament.date_played)
        assert timezone.localdate(tournament.date_played) == date(2026, 6, 15)
        assert tournament.state == "in_progress"

    @override_settings(TIME_ZONE="America/Chicago")
    def test_future_date_uses_default_not_active_timezone(self) -> None:
        with timezone.override("Asia/Tokyo"):
            tournament = self._create(990003, 3)

        assert tournament.date_played == timezone.make_aware(
            datetime(2026, 6, 18), timezone.get_default_timezone()
        )
        assert tournament.state == "future"


class TestTournamentConfigDateTest(TestCase):
    """TestTournamentConfig.create stores an aware midnight on today's date."""

    def test_create_stores_aware_midnight(self) -> None:
        config = TestTournamentConfig(
            key="aware_date", name="Aware Date", description="date", num_teams=0
        )
        with (
            patch("tests.helpers.tournament_config.date", wraps=date) as fixture_date,
            warnings.catch_warnings(),
        ):
            warnings.filterwarnings(
                "error",
                message=".*received a naive datetime.*",
                category=RuntimeWarning,
            )
            fixture_date.today.return_value = date(2026, 6, 15)
            tournament = config.create()

        tournament.refresh_from_db()
        assert tournament.date_played == timezone.make_aware(
            datetime(2026, 6, 15), timezone.get_default_timezone()
        )


class AwareMidnightTest(TestCase):
    @override_settings(TIME_ZONE="America/Chicago")
    def test_date_is_preserved_in_default_timezone(self) -> None:
        for day, offset in ((date(2026, 1, 15), -6), (date(2026, 6, 15), -5)):
            with self.subTest(day=day), timezone.override("Asia/Tokyo"):
                stamp = aware_midnight(day)
                assert timezone.is_aware(stamp)
                assert stamp.date() == day
                assert stamp.time() == time.min
                assert stamp.utcoffset() == timedelta(hours=offset)


class BracketFixtureDateTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)

    def test_bracket_and_roster_fixtures_store_aware_midnight(self) -> None:
        expected = aware_midnight(date.today())
        for populate in (
            populate_bracket_linking_scenario,
            populate_bracket_unset_winner_tournament,
            populate_bracket_placement_single,
            populate_bracket_placement_double,
            populate_knocked_out_roster_tournament,
        ):
            with self.subTest(populate=populate.__name__), warnings.catch_warnings():
                warnings.filterwarnings(
                    "error",
                    message=".*received a naive datetime.*",
                    category=RuntimeWarning,
                )
                tournament = populate(force=True)
                assert tournament is not None
                tournament.refresh_from_db()
                assert tournament.date_played == expected
