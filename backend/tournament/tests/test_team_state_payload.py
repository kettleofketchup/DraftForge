from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from common.game import GameType
from events.models import Event
from league.models import League
from org.models import Organization, OrgUser, OrgUserGameMmr
from tests.legacy_team_data import legacy_rename
from tournament.models import Team, Tournament
from tournament.services.team_state_payload import capture_team_payloads


class TeamStatePayloadTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="State ratings")
        self.league = League.objects.create(name="State league", organization=self.org)
        self.tournament = Tournament.objects.create(
            name="State cup", league=self.league, date_played=timezone.now()
        )
        self.captain = CustomUser.objects.create(username="state-captain")
        self.member = CustomUser.objects.create(username="state-member")
        self.team = Team.objects.create(
            name="Frozen", tournament=self.tournament, captain=self.captain
        )
        self.team.members.add(self.member, self.captain)
        self.org_user = OrgUser.objects.create(user=self.captain, organization=self.org)
        OrgUserGameMmr.objects.create(
            org_user=self.org_user, game_type=GameType.DOTA2, mmr=4000
        )
        OrgUserGameMmr.objects.create(
            org_user=self.org_user, game_type=GameType.DEADLOCK, mmr=1700
        )

    def test_sorted_distinct_rosters_and_captain_counted_once(self) -> None:
        payload = capture_team_payloads([self.team, self.team], using="default")[
            self.team.pk
        ]
        self.assertEqual(
            payload["member_ids"], sorted([self.member.pk, self.captain.pk])
        )
        self.assertEqual(
            payload["draft_mmr_by_user_id"],
            {str(self.captain.pk): 4000, str(self.member.pk): 0},
        )
        self.assertEqual(payload["total_draft_mmr"], 4000)
        self.assertEqual(payload["dropin_ids"], [])
        self.assertEqual(payload["left_ids"], [])
        self.assertEqual(payload["league_user_ids"], [])

    def test_contextual_deadlock_and_missing_defaults_not_global_ratings(self) -> None:
        self.tournament.game_type = GameType.DEADLOCK
        self.tournament.save(update_fields=["game_type"])
        payload = capture_team_payloads([self.team], using="default")[self.team.pk]
        self.assertEqual(payload["total_draft_mmr"], 1700)
        self.assertEqual(
            payload["rating_context"],
            {
                "organization_id": self.org.pk,
                "league_id": self.league.pk,
                "game_type": 2,
            },
        )
        other = Organization.objects.create(name="Other ratings")
        self.league.organization = other
        self.league.save(update_fields=["organization"])
        payload = capture_team_payloads([self.team], using="default")[self.team.pk]
        self.assertEqual(payload["total_draft_mmr"], 0)

    def test_uncached_capture_ignores_loaded_scalar_and_roster_caches(self) -> None:
        legacy_rename(self.team, "Persisted")
        self.team.name = "Stale"
        payload = capture_team_payloads([self.team], using="default")[self.team.pk]
        self.assertEqual(payload["name"], "Persisted")

    def test_no_org_defaults_and_no_personal_data_or_orguser_creation(self) -> None:
        loose = Team.objects.create(name="Loose", captain=self.member)
        before = OrgUser.objects.count()
        payload = capture_team_payloads([loose], using="default")[loose.pk]
        self.assertEqual(payload["total_draft_mmr"], 0)
        self.assertEqual(payload["draft_mmr_by_user_id"], {str(self.member.pk): 0})
        self.assertEqual(payload["draft_order"], 0)
        self.assertEqual(payload["points"], 0)
        self.assertIsNone(payload["placement"])
        self.assertIsNone(payload["deputy_captain_id"])
        self.assertEqual(OrgUser.objects.count(), before)
        self.assertEqual(
            set(payload),
            {
                "name",
                "captain_id",
                "deputy_captain_id",
                "member_ids",
                "dropin_ids",
                "left_ids",
                "league_user_ids",
                "draft_order",
                "points",
                "placement",
                "rating_context",
                "draft_mmr_by_user_id",
                "total_draft_mmr",
            },
        )

    def _event_tournament(self, league: League | None) -> Team:
        event_org = Organization.objects.create(name="Event ratings")
        tournament = Tournament.objects.create(
            name="Event cup", league=league, date_played=timezone.now()
        )
        Event.objects.create(
            organization=event_org,
            name="Event night",
            scheduled_at=timezone.now(),
            created_by=self.member,
            tournament=tournament,
        )
        rated = OrgUser.objects.create(user=self.captain, organization=event_org)
        OrgUserGameMmr.objects.create(
            org_user=rated, game_type=GameType.DOTA2, mmr=3100
        )
        team = Team.objects.create(
            name="Event team", tournament=tournament, captain=self.captain
        )
        team.members.add(self.captain, self.member)
        self.event_org = event_org
        return team

    def test_leagueless_event_tournament_records_event_organization_mmr(
        self,
    ) -> None:
        team = self._event_tournament(None)
        payload = capture_team_payloads([team], using="default")[team.pk]
        self.assertEqual(
            payload["rating_context"],
            {
                "organization_id": self.event_org.pk,
                "league_id": None,
                "game_type": int(GameType.DOTA2),
            },
        )
        self.assertEqual(payload["draft_mmr_by_user_id"][str(self.captain.pk)], 3100)
        self.assertEqual(payload["total_draft_mmr"], 3100)

    def test_league_without_organization_falls_back_to_event_organization(
        self,
    ) -> None:
        orphan = League.objects.create(name="Orphan league", organization=None)
        team = self._event_tournament(orphan)
        payload = capture_team_payloads([team], using="default")[team.pk]
        self.assertEqual(
            payload["rating_context"]["organization_id"], self.event_org.pk
        )
        self.assertEqual(payload["rating_context"]["league_id"], orphan.pk)
        self.assertEqual(payload["total_draft_mmr"], 3100)

    def test_batch_query_count_does_not_grow_per_team(self) -> None:
        teams = [
            Team.objects.create(
                name=f"Batch {n}", tournament=self.tournament, captain=self.captain
            )
            for n in range(20)
        ]
        with self.assertNumQueries(6):
            capture_team_payloads(teams, using="default")
