"""org_pk and org_theme in the five SSR payloads that belong to an organization."""

from datetime import timedelta
from typing import Any

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from draft.models import DraftTeam, HeroDraft
from events.models import Event
from league.models import League
from org.models import Organization, OrgTheme
from org.theme.schemas import OrgThemeUpdate
from org.theme.service import set_org_theme
from tournament.models import Game, Team, Tournament

LOGO = "https://example.com/theme-org.png"


class OrgThemeSSRTests(TestCase):
    """setUp writes in the test's transaction, so cacheops never serves these reads."""

    def setUp(self) -> None:
        self.client = APIClient()
        self.org = self._org("Themed Org")
        set_org_theme(
            self.org,
            actor=None,
            config=OrgThemeUpdate(base="aegis", primary="#0F766E", radius="medium"),
        )
        self.league = League.objects.create(
            name="Themed League", organization=self.org, steam_league_id=81001
        )

    def _org(self, name: str) -> Organization:
        return Organization.objects.create(name=name, logo=LOGO)

    def _event(self, org: Organization, **fields: Any) -> Event:
        return Event.objects.create(
            name=f"{org.name} Event",
            organization=org,
            **{"scheduled_at": timezone.now(), **fields},
        )

    def _tournament(self, league: League | None = None) -> Tournament:
        return Tournament.objects.create(
            name="Themed Cup", date_played=timezone.now(), league=league
        )

    def _hero_draft(self, tournament: Tournament | None) -> HeroDraft:
        draft = HeroDraft.objects.create(
            game=Game.objects.create(tournament=tournament, round=1)
        )
        for name in ("Alpha", "Beta"):
            team = Team.objects.create(name=name, tournament=tournament)
            DraftTeam.objects.create(draft=draft, tournament_team=team)
        return draft

    def _ssr(self, kind: str, pk: int) -> dict[str, Any]:
        resp = self.client.get(f"/api/{kind}/{pk}/ssr/")
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def _payloads(
        self, org: Organization, league: League | None
    ) -> dict[str, dict[str, Any]]:
        tournament = self._tournament(league)
        payloads = {
            "organizations": self._ssr("organizations", org.pk),
            "events": self._ssr("events", self._event(org).pk),
            "tournaments": self._ssr("tournaments", tournament.pk),
            "herodraft": self._ssr("herodraft", self._hero_draft(tournament).pk),
        }
        if league:
            payloads["leagues"] = self._ssr("leagues", league.pk)
        return payloads

    def test_payloads_match_the_theme_api(self) -> None:
        theme = self.client.get(f"/api/organizations/{self.org.pk}/theme/").json()[
            "theme"
        ]
        self.assertEqual(theme["primary"], "#0f766e")
        payloads = self._payloads(self.org, self.league)
        self.assertEqual(len(payloads), 5)
        for kind, payload in payloads.items():
            with self.subTest(kind=kind):
                self.assertEqual(payload["org_pk"], self.org.pk)
                self.assertEqual(payload["org_theme"], theme)

    def test_organization_without_a_theme_is_null(self) -> None:
        org = self._org("Plain Org")
        league = League.objects.create(
            name="Plain League", organization=org, steam_league_id=81002
        )
        for kind, payload in self._payloads(org, league).items():
            with self.subTest(kind=kind):
                self.assertEqual(payload["org_pk"], org.pk)
                self.assertIn("org_theme", payload)
                self.assertIsNone(payload["org_theme"])
        self.assertFalse(OrgTheme.objects.filter(organization=org).exists())

    def test_no_organization_keeps_both_keys_as_null(self) -> None:
        orphan_league = League.objects.create(name="Orphan", steam_league_id=81003)
        for kind, pk in (
            ("leagues", orphan_league.pk),
            ("tournaments", self._tournament().pk),
            ("tournaments", self._tournament(orphan_league).pk),
            ("herodraft", self._hero_draft(self._tournament()).pk),
            ("herodraft", self._hero_draft(None).pk),
        ):
            with self.subTest(kind=kind, pk=pk):
                payload = self._ssr(kind, pk)
                self.assertIsNone(payload["org_name"])
                self.assertIn("org_pk", payload)
                self.assertIsNone(payload["org_pk"])
                self.assertIn("org_theme", payload)
                self.assertIsNone(payload["org_theme"])

    def test_event_owned_tournament_reports_the_event_organization(self) -> None:
        tournament = self._tournament()
        older = self._org("Older Org")
        self._event(self.org, tournament=tournament)
        self._event(
            older,
            tournament=tournament,
            scheduled_at=timezone.now() - timedelta(days=7),
        )

        payload = self._ssr("tournaments", tournament.pk)
        self.assertEqual(payload["org_name"], "Themed Org")
        self.assertEqual(payload["org_logo"], LOGO)
        self.assertEqual(payload["org_pk"], self.org.pk)
        self.assertEqual(payload["org_theme"]["base"], "aegis")
        self.assertIsNone(payload["league_name"])

        payload = self._ssr("herodraft", self._hero_draft(tournament).pk)
        self.assertEqual(payload["org_name"], "Themed Org")
        self.assertEqual(payload["org_pk"], self.org.pk)
        self.assertEqual(payload["org_theme"]["base"], "aegis")
        self.assertNotIn("org_logo", payload)

    def test_league_organization_wins_over_the_event(self) -> None:
        tournament = self._tournament(self.league)
        self._event(self._org("Event Org"), tournament=tournament)
        self.assertEqual(self._ssr("tournaments", tournament.pk)["org_pk"], self.org.pk)

    def test_query_counts(self) -> None:
        with_league = self._tournament(self.league)
        event_only = self._tournament()
        event = self._event(self.org, tournament=event_only)
        league_draft = self._hero_draft(with_league)
        event_draft = self._hero_draft(event_only)
        # Without the theme: 1 for each payload, 3 for the hero draft's prefetches.
        for kind, pk, queries in (
            ("organizations", self.org.pk, 2),
            ("leagues", self.league.pk, 2),
            ("events", event.pk, 2),
            ("tournaments", with_league.pk, 2),
            ("tournaments", event_only.pk, 3),
            ("herodraft", league_draft.pk, 4),
            ("herodraft", event_draft.pk, 5),
        ):
            with self.subTest(kind=kind, pk=pk), self.assertNumQueries(queries):
                self._ssr(kind, pk)
