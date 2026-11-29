"""current_user.active_drafts lists a team draft only to the captain on the clock."""

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import Draft, DraftRound
from draft.services.team_history import draft_action
from tournament.models import Team, Tournament

CURRENT_USER_URL = "/api/current_user"


@override_settings(CACHEOPS_ENABLED=False)
class ActiveTeamDraftTests(TestCase):
    def setUp(self) -> None:
        self.tournament = Tournament.objects.create(
            name="Active Draft Cup", date_played=timezone.now(), state="in_progress"
        )
        self.captain = CustomUser.objects.create_user(username="ad_cap", password="x")
        self.other_captain = CustomUser.objects.create_user(
            username="ad_cap2", password="x"
        )
        self.member = CustomUser.objects.create_user(username="ad_member", password="x")
        team = Team.objects.create(
            tournament=self.tournament, name="AD A", captain=self.captain
        )
        team.members.add(self.member)
        Team.objects.create(
            tournament=self.tournament, name="AD B", captain=self.other_captain
        )
        self.draft = Draft.objects.create(tournament=self.tournament)
        self.round = DraftRound.objects.create(
            draft=self.draft, captain=self.captain, pick_number=1
        )

    def active_drafts(self, user: CustomUser) -> list[dict[str, object]]:
        client = APIClient()
        client.force_authenticate(user)
        response = client.get(CURRENT_USER_URL)
        self.assertEqual(response.status_code, 201)
        return response.json()["active_drafts"]

    def test_captain_on_the_clock_has_the_draft(self) -> None:
        drafts = self.active_drafts(self.captain)
        self.assertEqual(
            [(d["type"], d["tournament_pk"]) for d in drafts],
            [("team_draft", self.tournament.pk)],
        )

    def test_teammate_and_other_captain_have_none(self) -> None:
        self.assertEqual(self.active_drafts(self.member), [])
        self.assertEqual(self.active_drafts(self.other_captain), [])

    def test_made_pick_clears_it(self) -> None:
        with draft_action():
            self.round.choice = self.member
            self.round.save()
        self.assertEqual(self.active_drafts(self.captain), [])
