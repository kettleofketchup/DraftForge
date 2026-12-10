from datetime import date
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import (
    HeroDraft,
    HeroDraftChatMembership,
    HeroDraftChatMessage,
    HeroDraftEvent,
    HeroDraftRound,
)
from draft.services.configuration.creation import create_draft_for_game
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from tournament.models import Game, Team, Tournament


class ResetFixture:
    staff: CustomUser
    owner: Tournament
    teams: list[Team]
    game: Game

    def setUp(self) -> None:
        self.staff = CustomUser.objects.create_user(
            username="reset_staff", is_staff=True
        )
        self.owner = Tournament.objects.create(name="Reset", date_played=date.today())
        self.teams = []
        for index in range(3):
            cap = CustomUser.objects.create_user(username=f"reset_cap{index}")
            team = Team.objects.create(
                tournament=self.owner, name=f"Reset{index}", captain=cap
            )
            team.members.add(cap)
            self.teams.append(team)
        self.game = Game.objects.create(
            tournament=self.owner, radiant_team=self.teams[0], dire_team=self.teams[1]
        )

    def bind(self, profile: str) -> None:
        subject = RegistrySubject(kind="game", pk=self.game.pk)
        bind_fixture_subject(subject, profile)
        self.addCleanup(unbind_fixture_subject, subject)

    def make_draft(self, synthetic: bool = False) -> HeroDraft:
        if synthetic:
            self.owner.game_type = 2
            self.owner.people_per_team = 6
            self.owner.save()
            options = self.owner.get_draft_options(fresh=True)
            options.hero_draft_config = {
                "schema_version": 1,
                "preset_key": "synthetic-deadlock-16",
                "preset_version": "1",
            }
            options.save()
            self.bind("synthetic-v1")
        draft = create_draft_for_game(self.game.pk)
        first = draft.draft_teams.order_by("pk").first()
        first.is_ready = True
        first.is_first_pick = True
        first.save()
        draft.roll_winner = first
        draft.state = "drafting"
        draft.resuming_until = timezone.now()
        draft.save()
        HeroDraftRound.objects.create(
            draft=draft, draft_team=first, round_number=1, action_type="ban", hero_id=1
        )
        HeroDraftEvent.objects.create(draft=draft, event_type="draft_started")
        for kind in ("suggest_pick", "unsuggest_pick"):
            HeroDraftChatMessage.objects.create(
                draft=draft,
                team=self.teams[0],
                sender=self.teams[0].captain,
                channel="team",
                kind=kind,
                hero_id=1,
            )
        return draft

    def request_reset(self, draft: HeroDraft) -> Response:
        client = APIClient()
        client.force_authenticate(self.staff)
        return client.post(f"/api/herodraft/{draft.pk}/reset/")


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class ConfigurationResetTests(ResetFixture, TestCase):
    def test_separate_request_adopts_same_lineage_successor_and_timers(self) -> None:
        draft = self.make_draft(synthetic=True)
        memberships = list(HeroDraftChatMembership.objects.filter(draft=draft).values())
        event = draft.events.get()
        messages = list(draft.chat_messages.values())
        self.bind("synthetic-v2")
        options = self.owner.get_draft_options(fresh=True)
        options.hero_grace_time_ms = 1234
        options.hero_reserve_time_ms = 5678
        options.save()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.request_reset(draft)
        self.assertEqual(response.status_code, 200, response.data)
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 2)
        self.assertEqual(draft.draft_config["catalog_version"], "2")
        self.assertIn(33, draft.draft_config["eligible_hero_ids"])
        self.assertNotIn(32, draft.draft_config["eligible_hero_ids"])
        self.assertEqual(draft.grace_time_ms, 1234)
        self.assertIsNone(draft.resuming_until)
        self.assertFalse(draft.rounds.exists())
        self.assertTrue(draft.events.filter(pk=event.pk).exists())
        self.assertEqual(list(draft.chat_messages.values()), messages)
        self.assertEqual(
            list(HeroDraftChatMembership.objects.filter(draft=draft).values()),
            memberships,
        )
        for team in draft.draft_teams.all():
            self.assertFalse(team.is_ready)
            self.assertIsNone(team.is_first_pick)
            self.assertEqual(team.reserve_time_remaining, 5678)

    def test_lineage_change_rejects_without_destructive_writes(self) -> None:
        draft = self.make_draft()
        before = HeroDraft.objects.filter(pk=draft.pk).values().get()
        memberships = list(HeroDraftChatMembership.objects.filter(draft=draft).values())
        self.owner.game_type = 2
        self.owner.people_per_team = 6
        self.owner.save()
        options = self.owner.get_draft_options(fresh=True)
        options.hero_draft_config = {
            "schema_version": 1,
            "preset_key": "synthetic-deadlock-16",
            "preset_version": "1",
        }
        options.save()
        self.bind("synthetic-v1")
        with (
            patch("draft.views.hero.broadcast_herodraft_event") as broadcast,
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.request_reset(draft)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["code"], "catalog_change_requires_new_draft")
        self.assertEqual(HeroDraft.objects.filter(pk=draft.pk).values().get(), before)
        self.assertEqual(
            list(HeroDraftChatMembership.objects.filter(draft=draft).values()),
            memberships,
        )
        self.assertEqual(draft.rounds.count(), 1)
        self.assertEqual(draft.events.count(), 1)
        broadcast.assert_not_called()

    def test_backfilled_dota_in_unconfigured_deadlock_rejects_explicit_reset(
        self,
    ) -> None:
        draft = self.make_draft()
        self.owner.game_type = 2
        self.owner.save()
        response = self.request_reset(draft)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["code"], "deadlock_preset_required")
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 1)
        self.assertEqual(draft.rounds.count(), 1)
        self.assertEqual(draft.events.count(), 1)

    def test_withdrawn_preset_rejects_without_resetting(self) -> None:
        draft = self.make_draft(synthetic=True)
        self.bind("synthetic-withdrawn")
        before = HeroDraft.objects.filter(pk=draft.pk).values().get()
        response = self.request_reset(draft)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(HeroDraft.objects.filter(pk=draft.pk).values().get(), before)
        self.assertEqual(draft.rounds.count(), 1)
        self.assertEqual(draft.chat_messages.count(), 2)
