from django.test import TestCase
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from seasons.models import Season, SeasonLog
from seasons.services.lifecycle import transition
from seasons.tests.fixtures import (
    make_match,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)
from seasons.tests.test_permissions_matrix import transition_url


class LifecycleTest(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.admin = CustomUser.objects.create_user(
            username="lifecycle_admin", password="x", is_staff=True
        )

    def assert_refused(self, season: Season, to: str, code: str) -> None:
        with self.assertRaises(ValidationError) as ctx:
            transition(season, to, self.admin)
        self.assertEqual(ctx.exception.detail["code"], code)
        season.refresh_from_db()

    def test_open_registration_validates(self) -> None:
        season = make_season(self.league)
        Season.objects.filter(pk=season.pk).update(roster_min=8, roster_max=7)
        self.assert_refused(season, "registration_open", "invalid_roster_size")
        Season.objects.filter(pk=season.pk).update(
            roster_min=5, format="swiss", swiss_rounds=None
        )
        self.assert_refused(season, "registration_open", "swiss_rounds_required")
        Season.objects.filter(pk=season.pk).update(swiss_rounds=3, timezone="Bad/Zone")
        self.assert_refused(season, "registration_open", "invalid_timezone")
        self.assertEqual(season.status, "draft")
        Season.objects.filter(pk=season.pk).update(timezone="UTC")
        self.assertEqual(
            transition(season, "registration_open", self.admin).status,
            "registration_open",
        )

    def test_close_and_reopen_registration(self) -> None:
        season = make_season(self.league, status="registration_open")
        season = transition(season, "registration_closed", self.admin)
        self.assertEqual(season.status, "registration_closed")
        season = transition(season, "registration_open", self.admin)
        self.assertEqual(season.status, "registration_open")
        season = transition(season, "registration_closed", self.admin)
        team_a = make_team(season, make_org_member(self.org))
        team_b = make_team(season, make_org_member(self.org))
        make_match(season, team_a, team_b)
        self.assert_refused(season, "registration_open", "bad_transition")

    def test_cancel_from_registration_open(self) -> None:
        season = make_season(self.league, status="registration_open")
        self.assertEqual(
            transition(season, "cancelled", self.admin).status, "cancelled"
        )
        closed = make_season(self.league, status="registration_closed")
        self.assertEqual(
            transition(closed, "cancelled", self.admin).status, "cancelled"
        )

    def test_draft_to_cancelled_refused(self) -> None:
        season = make_season(self.league)
        response = APIClient()
        response.force_authenticate(self.admin)
        result = response.post(
            transition_url(season), {"to": "cancelled"}, format="json"
        )
        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.json()["code"], "bad_transition")
        season.refresh_from_db()
        self.assertEqual(season.status, "draft")

    def test_illegal_transition_refused(self) -> None:
        season = make_season(self.league)
        for to in ("regular_season", "registration_closed", "completed", "draft"):
            with self.subTest(to=to):
                self.assert_refused(season, to, "bad_transition")
        cancelled = make_season(self.league, status="cancelled")
        self.assert_refused(cancelled, "registration_open", "bad_transition")

    def test_transition_writes_log_and_structlog_event(self) -> None:
        season = make_season(self.league)
        with capture_logs() as logs:
            transition(season, "registration_open", self.admin)
        row = SeasonLog.objects.get(season=season, action="season_transition")
        self.assertEqual(row.actor, self.admin)
        self.assertEqual(row.details["from"], "draft")
        self.assertEqual(row.details["to"], "registration_open")
        events = [e for e in logs if e["event"] == "season_transition"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["system"], "seasons")
        self.assertEqual(events[0]["subsystem"], "lifecycle")
        self.assertEqual(events[0]["season_id"], season.pk)
