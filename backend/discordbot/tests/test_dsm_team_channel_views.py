from datetime import timedelta
from typing import Any

from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.response import Response
from social_django.models import UserSocialAuth

from app.models import CustomUser
from common.internal_api.auth import InternalServiceUser
from discordbot.models import DiscordManagedChannel, DiscordServerManagement
from discordbot.server_management import channel_tasks, channels_service, jobs
from discordbot.server_management.channel_tasks import (
    create_team_channels,
    remove_team_channels,
)
from discordbot.server_management.channels_service import (
    attach_event_channel_flags as _attach_discord_channel_flags,
)
from discordbot.server_management.constants import scope_job_key
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    DueCleanup,
    JobUpdate,
    RecordUpdate,
    RecordUpdateResponse,
    WriteFenceRequest,
)
from discordbot.server_management.move_tasks import move_players
from discordbot.server_management.schemas_channels import (
    JobAccepted,
    JobStatus,
    TeamChannelsResponse,
)
from discordbot.tests.dsm_view_support import (
    CATEGORY,
    VOICE,
    DsmViewTestCase,
    G,
    channel,
    scenario,
)
from discordbot.tests.test_dsm_channel_tasks import (
    FakeApi as ChannelFakeApi,
)
from discordbot.tests.test_dsm_channel_tasks import (
    FakeClient as ChannelFakeClient,
)
from events.models import Event, EventTeam
from league.models import League
from org.models import Organization, OrgLog
from tournament.models import Team, Tournament
from tournament.serializers.users import tournament_organization

LOBBY_ID = "920000000000000050"


class TeamChannelViewTestCase(DsmViewTestCase):
    league_staff: CustomUser
    player: CustomUser
    league: League
    tournament: Tournament
    teams: list[Team]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.league_staff = CustomUser.objects.create_user(
            username="dsmt_league_staff", password="x"
        )
        cls.player = CustomUser.objects.create_user(
            username="dsmt_player", password="x", discordId="920000000000000060"
        )
        cls.league = League.objects.create(
            organization=cls.org, name="Team Channel League", steam_league_id=93091
        )
        cls.league.staff.add(cls.league_staff)
        cls.tournament = Tournament.objects.create(
            name="Channel Cup", date_played=timezone.now(), league=cls.league
        )
        cls.teams = [
            Team.objects.create(tournament=cls.tournament, name="Team A"),
            Team.objects.create(tournament=cls.tournament, name="Team B"),
        ]
        UserSocialAuth.objects.create(
            user=cls.player, provider="discord", uid="920000000000000060"
        )
        cls.teams[0].members.add(cls.player)

    def setUp(self) -> None:
        super().setUp()
        self.publish = self.patch(
            "discordbot.server_management.views_team_channels.publish_task"
        )
        self.client.force_authenticate(self.staff)
        self.url = f"/api/discord/tournaments/{self.tournament.pk}/discord-channels/"

    def enable(self, **fields: Any) -> DiscordServerManagement:
        return self.ready(state=DiscordServerManagement.State.ENABLED, **fields)

    def accepted(self, response: Response) -> str:
        self.assertEqual(response.status_code, 202, response.content)
        return JobAccepted.model_validate(response.json()).job_id

    def create(self, **body: Any) -> Response:
        return self.client.post(
            self.url, {"category_id": CATEGORY, **body}, format="json"
        )

    def active_record(
        self, team: Team, channel_id: str, *, parent: str = CATEGORY
    ) -> DiscordManagedChannel:
        row = DiscordServerManagement.objects.get(organization=self.org)
        return DiscordManagedChannel.objects.create(
            management=row,
            guild_id=row.guild_id,
            channel_id=channel_id,
            parent_id=parent,
            kind=DiscordManagedChannel.Kind.TEAM_VOICE,
            tournament=self.tournament,
            team=team,
            name=team.name,
            user_limit=5,
            state=DiscordManagedChannel.State.ACTIVE,
        )


class TeamChannelAuthTests(TeamChannelViewTestCase):
    def test_org_staff_with_edit_pass(self) -> None:
        self.enable()
        job_id = self.accepted(self.create())
        jobs.update_job(job_id, JobUpdate(state="done", release_scope=True))
        self.accepted(self.client.delete(self.url))

    def test_league_staff_not_on_roster_403(self) -> None:
        self.enable()
        self.client.force_authenticate(self.league_staff)
        self.error(self.create(), 403, "not_permitted")
        self.error(self.client.get(self.url), 403, "not_permitted")

    def test_site_admin_not_on_roster_403(self) -> None:
        self.enable()
        self.client.force_authenticate(self.site_admin)
        self.error(self.create(), 403, "not_permitted")

    def test_scope_org_must_match_management(self) -> None:
        self.enable()
        other_owner = CustomUser.objects.create_user(username="dsmt_o", password="x")
        other = Organization.objects.create(name="Other Org", owner=other_owner)
        other.staff.add(self.staff)
        other_league = League.objects.create(
            organization=other, name="Other League", steam_league_id=93092
        )
        other_tournament = Tournament.objects.create(
            name="Other Cup", date_played=timezone.now(), league=other_league
        )
        response = self.client.post(
            f"/api/discord/tournaments/{other_tournament.pk}/discord-channels/",
            {"category_id": CATEGORY},
            format="json",
        )
        self.error(response, 409, "unverified_guild")
        self.publish.assert_not_called()

    def test_management_disabled_409(self) -> None:
        self.ready()
        self.error(self.create(), 409, "management_disabled")
        self.error(
            self.client.post(
                f"{self.url}move/", {"direction": "to_teams"}, format="json"
            ),
            409,
            "management_disabled",
        )


class TeamChannelJobTests(TeamChannelViewTestCase):
    def test_create_claims_and_enqueues_202(self) -> None:
        self.enable()
        job_id = self.accepted(self.create())
        claims = DiscordManagedChannel.objects.filter(tournament=self.tournament)
        self.assertEqual(claims.count(), 2)
        self.assertTrue(all(c.state == "creating" for c in claims))
        task, args, countdown = self.publish.call_args.args
        self.assertIs(task, create_team_channels)
        self.assertEqual(args[0], job_id)
        self.assertEqual(args[1:4], ["tournament", self.tournament.pk, CATEGORY])
        self.assertEqual(sorted(args[4]), sorted(c.pk for c in claims))
        self.assertEqual(
            cache.get(scope_job_key("tournament", self.tournament.pk)), job_id
        )
        status = JobStatus.model_validate(
            self.client.get(f"/api/discord/discord-jobs/{job_id}/").json()
        )
        self.assertEqual((status.kind, status.state), ("create", "queued"))

    def test_second_create_while_job_running_409(self) -> None:
        self.enable()
        self.accepted(self.create())
        self.error(self.create(), 409, "job_in_progress")
        self.error(self.client.delete(self.url), 409, "job_in_progress")
        self.assertEqual(
            DiscordManagedChannel.objects.filter(tournament=self.tournament).count(),
            len(self.teams),
        )
        self.assertEqual(self.publish.call_count, 1)

    def test_lock_released_by_terminal_job_update(self) -> None:
        self.enable()
        job_id = self.accepted(self.create())
        jobs.update_job(job_id, JobUpdate(state="done", release_scope=True))
        self.accepted(self.client.delete(self.url))

    def test_enqueue_failure_releases_lock_and_claims(self) -> None:
        self.enable()
        self.publish.side_effect = OSError("broker down")
        self.error(self.create(), 503, "enqueue_failed")
        self.assertFalse(
            DiscordManagedChannel.objects.filter(tournament=self.tournament).exists()
        )
        self.assertIsNone(cache.get(scope_job_key("tournament", self.tournament.pk)))

    def test_claim_error_releases_lock_and_fails_job(self) -> None:
        self.enable()
        self.patch(
            "discordbot.server_management.channels_service.claim_team_channels",
            side_effect=RuntimeError("boom"),
        )
        with self.assertRaises(RuntimeError):
            self.create()
        self.assertIsNone(cache.get(scope_job_key("tournament", self.tournament.pk)))
        self.assertFalse(
            DiscordManagedChannel.objects.filter(tournament=self.tournament).exists()
        )
        self.publish.assert_not_called()

    def test_category_full_409(self) -> None:
        self.enable()
        children = [
            channel(str(930000000000000000 + i), f"Voice {i}", 2, CATEGORY)
            for i in range(49)
        ]
        self.arm(
            scenario(channels=[channel(CATEGORY, "Tournament Category", 4), *children])
        )
        self.error(self.create(), 409, "category_full")
        self.assertFalse(
            DiscordManagedChannel.objects.filter(tournament=self.tournament).exists()
        )
        self.assertIsNone(cache.get(scope_job_key("tournament", self.tournament.pk)))
        self.publish.assert_not_called()

    def test_unknown_category_409(self) -> None:
        self.enable()
        self.error(self.create(category_id=VOICE), 409, "unknown_id")

    def test_remove_enqueues(self) -> None:
        self.enable()
        job_id = self.accepted(self.client.delete(self.url))
        task, args, _ = self.publish.call_args.args
        self.assertIs(task, remove_team_channels)
        self.assertEqual(args, [job_id, "tournament", self.tournament.pk, False, None])

    def test_move_to_teams_enqueues(self) -> None:
        self.enable()
        job_id = self.accepted(
            self.client.post(
                f"{self.url}move/", {"direction": "to_teams"}, format="json"
            )
        )
        task, args, _ = self.publish.call_args.args
        self.assertIs(task, move_players)
        self.assertEqual(args, [job_id, "tournament", self.tournament.pk, "to_teams"])
        self.assertEqual(jobs.get_job(job_id)["kind"], "move_to_teams")

    def test_move_to_lobby_without_lobby_409(self) -> None:
        self.enable()
        self.active_record(self.teams[0], VOICE)
        self.error(
            self.client.post(
                f"{self.url}move/", {"direction": "to_lobby"}, format="json"
            ),
            409,
            "no_lobby",
        )
        self.publish.assert_not_called()

    def test_move_to_lobby_with_lobby_enqueues(self) -> None:
        row = self.enable()
        row.categories.update(lobby_channel_id=LOBBY_ID)
        self.active_record(self.teams[0], VOICE)
        self.accepted(
            self.client.post(
                f"{self.url}move/", {"direction": "to_lobby"}, format="json"
            )
        )

    def test_event_with_tournament_delegates(self) -> None:
        self.enable()
        event = Event.objects.create(
            organization=self.org,
            name="Linked Event",
            scheduled_at=timezone.now(),
            tournament=self.tournament,
        )
        job_id = self.accepted(
            self.client.post(
                f"/api/discord/events/{event.pk}/discord-channels/",
                {"category_id": CATEGORY},
                format="json",
            )
        )
        self.assertEqual(
            self.publish.call_args.args[1][1:3], ["tournament", self.tournament.pk]
        )
        self.assertEqual(
            DiscordManagedChannel.objects.filter(tournament=self.tournament).count(), 2
        )
        self.assertEqual(
            cache.get(scope_job_key("tournament", self.tournament.pk)), job_id
        )
        self.error(self.create(), 409, "job_in_progress")

    def test_event_without_tournament_uses_event_teams(self) -> None:
        self.enable()
        event = Event.objects.create(
            organization=self.org, name="Solo Event", scheduled_at=timezone.now()
        )
        EventTeam.objects.create(event=event, name="Event Team", captain=self.player)
        url = f"/api/discord/events/{event.pk}/discord-channels/"
        self.accepted(self.client.post(url, {"category_id": CATEGORY}, format="json"))
        self.assertEqual(self.publish.call_args.args[1][1:3], ["event", event.pk])
        claim = DiscordManagedChannel.objects.get(event=event)
        self.assertEqual(claim.name, "Event Team")
        self.assertIsNone(claim.tournament_id)
        body = TeamChannelsResponse.model_validate(self.client.get(url).json())
        self.assertEqual(body.scope_kind, "event")
        self.assertEqual([t.name for t in body.teams], ["Event Team"])

    def test_job_status_requester_or_org_reader_only(self) -> None:
        self.enable()
        job_id = self.accepted(self.create())
        url = f"/api/discord/discord-jobs/{job_id}/"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_authenticate(self.outsider)
        self.error(self.client.get(url), 403, "not_permitted")
        self.client.force_authenticate(self.league_staff)
        self.error(self.client.get(url), 403, "not_permitted")
        missing = "00000000-0000-4000-8000-000000000000"
        self.assertEqual(
            self.client.get(f"/api/discord/discord-jobs/{missing}/").status_code, 404
        )

    def test_job_orglog_counts_only(self) -> None:
        self.enable()
        job_id = self.accepted(
            self.client.post(
                f"{self.url}move/", {"direction": "to_teams"}, format="json"
            )
        )
        report = [
            {"user_pk": self.player.pk, "outcome": "moved", "detail": None},
            {"user_pk": self.staff.pk, "outcome": "not_in_voice", "detail": None},
        ]
        jobs.update_job(
            job_id, JobUpdate(state="done", report=report, release_scope=True)
        )
        jobs.update_job(job_id, JobUpdate(state="done", report=report))
        logs = OrgLog.objects.nocache().filter(action="discord_move_players")
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs[0].actor, self.staff)
        self.assertEqual(logs[0].details["counts"], {"moved": 1, "not_in_voice": 1})
        status = JobStatus.model_validate(
            self.client.get(f"/api/discord/discord-jobs/{job_id}/").json()
        )
        self.assertEqual([m.outcome for m in status.moves], ["moved", "not_in_voice"])

    def test_get_lists_records_and_plan(self) -> None:
        row = self.enable()
        row.categories.update(lobby_channel_id=LOBBY_ID)
        self.active_record(self.teams[0], VOICE)
        body = TeamChannelsResponse.model_validate(self.client.get(self.url).json())
        self.assertTrue(body.enabled)
        self.assertTrue(body.can_manage)
        self.assertEqual(body.category_id, CATEGORY)
        self.assertEqual([c.channel_id for c in body.categories], [CATEGORY])
        self.assertEqual(body.lobby.id if body.lobby else None, LOBBY_ID)
        self.assertEqual([t.name for t in body.teams], ["Team A", "Team B"])
        self.assertIsNotNone(body.teams[0].record_id)
        self.assertIsNone(body.teams[1].record_id)
        self.assertEqual(
            [(m.user_pk, m.linked) for m in body.teams[0].members],
            [(self.player.pk, True)],
        )
        self.assertEqual([r.channel_id for r in body.records], [VOICE])
        self.assertIsNone(body.job)

    def test_get_reports_running_job(self) -> None:
        self.enable()
        job_id = self.accepted(self.create())
        body = TeamChannelsResponse.model_validate(self.client.get(self.url).json())
        self.assertEqual(body.job.job_id if body.job else None, job_id)

    def test_get_while_disabled_reads(self) -> None:
        body = TeamChannelsResponse.model_validate(self.client.get(self.url).json())
        self.assertFalse(body.enabled)
        self.assertFalse(body.can_manage)


class PayloadFlagTests(TeamChannelViewTestCase):
    def viewer(self) -> dict[str, Any]:
        response = self.client.get(f"/api/tournaments/{self.tournament.pk}/viewer/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def event(self) -> Event:
        return Event.objects.create(
            organization=self.org, name="Flag Event", scheduled_at=timezone.now()
        )

    def flags(self, payload: dict[str, Any]) -> tuple[bool, bool]:
        return (
            payload["discord_management_enabled"],
            payload["can_manage_discord_channels"],
        )

    def test_payload_flags(self) -> None:
        self.enable()
        event = self.event()
        self.assertEqual(self.flags(self.viewer()), (True, True))
        self.assertEqual(
            self.flags(self.client.get(f"/api/events/{event.pk}/").json()),
            (True, True),
        )
        listed = self.client.get(f"/api/events/?organization={self.org.pk}").json()
        rows = listed if isinstance(listed, list) else listed["results"]
        self.assertEqual(
            self.flags(next(r for r in rows if r["id"] == event.pk)), (True, True)
        )
        self.client.force_authenticate(self.league_staff)
        self.assertEqual(self.flags(self.viewer()), (True, False))

    def test_payload_flags_anonymous_detail_and_list(self) -> None:
        self.enable()
        event = self.event()
        self.client.force_authenticate(None)
        self.assertEqual(
            self.flags(self.client.get(f"/api/events/{event.pk}/").json()),
            (False, False),
        )
        listed = self.client.get(f"/api/events/?organization={self.org.pk}").json()
        rows = listed if isinstance(listed, list) else listed["results"]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(self.flags(row), (False, False))

    def test_payload_flags_internal_service_detail_and_list(self) -> None:
        self.enable()
        event = self.event()
        self.client.force_authenticate(InternalServiceUser())
        detail = self.client.get(f"/api/events/{event.pk}/")
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertEqual(self.flags(detail.json()), (True, False))
        listed = self.client.get(f"/api/events/?organization={self.org.pk}")
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertEqual(self.listed_flags()[event.pk], (True, False))

    @override_settings(CACHEOPS_ENABLED=True)
    def test_flags_per_viewer_after_cache(self) -> None:
        self.enable()
        event = self.event()
        url = f"/api/events/{event.pk}/"
        self.assertEqual(self.flags(self.client.get(url).json()), (True, True))
        self.client.force_authenticate(self.league_staff)
        self.assertEqual(self.flags(self.client.get(url).json()), (True, False))
        detail = self.client.get(f"/api/tournaments/{self.tournament.pk}/").json()
        self.assertNotIn("discord_management_enabled", detail)
        self.assertNotIn("can_manage_discord_channels", detail)

    @override_settings(CACHEOPS_ENABLED=True)
    def test_flags_fresh_after_disable(self) -> None:
        row = self.enable()
        event = self.event()
        url = f"/api/events/{event.pk}/"
        self.assertEqual(self.flags(self.client.get(url).json()), (True, True))
        self.assertEqual(self.flags(self.viewer()), (True, True))
        DiscordServerManagement.objects.filter(pk=row.pk).update(
            state=DiscordServerManagement.State.REVOKING
        )
        self.assertEqual(self.flags(self.client.get(url).json()), (False, False))
        self.assertEqual(self.flags(self.viewer()), (False, False))

    def test_league_less_tournament_uses_source_event_org(self) -> None:
        self.enable()
        tournament = Tournament.objects.create(
            name="Event Cup", date_played=timezone.now()
        )
        Event.objects.create(
            organization=self.org,
            name="Spawning Event",
            scheduled_at=timezone.now(),
            tournament=tournament,
        )
        response = self.client.get(f"/api/tournaments/{tournament.pk}/viewer/")
        self.assertEqual(self.flags(response.json()), (True, True))

    def test_own_organization_replaces_the_orgless_league_check(self) -> None:
        self.enable()
        orgless = League.objects.create(name="Own Orgless", steam_league_id=93095)
        for own, expected in ((self.org, (True, True)), (None, (True, False))):
            with self.subTest(own=own):
                tournament = Tournament.objects.create(
                    name="Orgless Cup",
                    date_played=timezone.now(),
                    league=orgless,
                    organization=own,
                )
                self.linked_event(tournament)
                response = self.client.get(f"/api/tournaments/{tournament.pk}/viewer/")
                self.assertEqual(self.flags(response.json()), expected)

    def linked_event(self, tournament: Tournament, name: str = "Linked") -> Event:
        return Event.objects.create(
            organization=self.org,
            name=name,
            scheduled_at=timezone.now(),
            tournament=tournament,
        )

    def listed_flags(self) -> dict[int, tuple[bool, bool]]:
        listed = self.client.get(f"/api/events/?organization={self.org.pk}").json()
        rows = listed if isinstance(listed, list) else listed["results"]
        return {r["id"]: self.flags(r) for r in rows}

    def test_event_with_tournament_flags(self) -> None:
        self.enable()
        event = self.linked_event(self.tournament)
        detail = self.client.get(f"/api/events/{event.pk}/").json()
        self.assertEqual(self.flags(detail), (True, True))
        self.assertEqual(self.listed_flags()[event.pk], (True, True))
        self.client.force_authenticate(self.league_staff)
        self.assertEqual(self.listed_flags()[event.pk], (True, False))

    def test_event_with_tournament_in_other_org_league(self) -> None:
        self.enable()
        other = Organization.objects.create(name="Other Flag Org", owner=self.owner)
        league = League.objects.create(
            organization=other, name="Other Flag League", steam_league_id=93092
        )
        tournament = Tournament.objects.create(
            name="Other Cup", date_played=timezone.now(), league=league
        )
        event = self.linked_event(tournament)
        detail = self.client.get(f"/api/events/{event.pk}/").json()
        self.assertEqual(self.flags(detail), (False, False))
        self.assertEqual(self.listed_flags()[event.pk], (False, False))
        self.error(
            self.client.post(
                f"/api/discord/events/{event.pk}/discord-channels/",
                {"category_id": CATEGORY},
                format="json",
            ),
            403,
            "not_permitted",
        )

    def flag_queries(self, events: list[Event]) -> int:
        items: list[dict[str, Any]] = [
            {
                "id": ev.pk,
                "user_can_manage": True,
                "discord_management_enabled": False,
                "can_manage_discord_channels": False,
            }
            for ev in events
        ]
        by_pk = {
            ev.pk: ev
            for ev in Event.objects.nocache().filter(pk__in=[e.pk for e in events])
        }
        with CaptureQueriesContext(connection) as ctx:
            _attach_discord_channel_flags(items, by_pk, self.staff)
        self.assertTrue(all(self.flags(i) == (True, True) for i in items), items)
        return len(ctx)

    def test_list_flag_queries_constant_in_linked_events(self) -> None:
        self.enable()
        orgless = League.objects.create(name="Flag Orgless", steam_league_id=93094)
        now = timezone.now()

        def batch(i: int) -> list[Event]:
            leagued = Tournament.objects.create(
                name=f"Cup {i}", date_played=now, league=self.league
            )
            loose = Tournament.objects.create(name=f"Loose {i}", date_played=now)
            stray = Tournament.objects.create(
                name=f"Stray {i}", date_played=now, league=orgless
            )
            return [
                self.linked_event(leagued, f"Linked {i}"),
                self.linked_event(loose, f"Loose {i}"),
                self.linked_event(stray, f"Stray {i}"),
                self.event(),
            ]

        orgless.staff.add(self.staff)
        first = batch(0)
        one = self.flag_queries(first)
        many = first + [e for i in range(1, 6) for e in batch(i)]
        self.assertEqual(self.flag_queries(many), one)


class ScopeOrgTests(TeamChannelViewTestCase):
    def test_matches_tournament_organization(self) -> None:
        now = timezone.now()
        other = Organization.objects.create(name="Scope Other Org", owner=self.owner)
        orgless = League.objects.create(name="Orgless League", steam_league_id=93093)
        cases = [
            self.tournament,
            Tournament.objects.create(name="Loose", date_played=now),
            Tournament.objects.create(name="Orgless", date_played=now, league=orgless),
            Tournament.objects.create(name="Orphan", date_played=now),
        ]
        for tournament in cases[1:3]:
            Event.objects.create(
                organization=other,
                name="Older",
                scheduled_at=now - timedelta(days=1),
                tournament=tournament,
            )
            Event.objects.create(
                organization=self.org,
                name="Newer",
                scheduled_at=now,
                tournament=tournament,
            )
        for tournament in cases:
            tournament = Tournament.objects.select_related("league").get(
                pk=tournament.pk
            )
            org = tournament_organization(tournament, fresh=True)
            self.assertEqual(
                channels_service.scope_org_id(tournament),
                org.pk if org else None,
                tournament.name,
            )
        self.assertEqual(channels_service.scope_org_id(cases[2]), self.org.pk)


class ReviewCreationTests(TeamChannelViewTestCase):
    def test_handled_timeout_does_not_release_claim_for_repeated_posts(self) -> None:
        self._assert_ambiguous_create(Err(DiscordWriteError.http_error))

    def test_server_error_does_not_release_claim_for_repeated_posts(self) -> None:
        self._assert_ambiguous_create(Err(DiscordWriteError.http_error, 502))

    def _assert_ambiguous_create(self, error: Err) -> None:
        self.teams[1].delete()
        self.enable()
        api = ChannelFakeApi()
        api.channels = [
            {
                "id": CATEGORY,
                "guild_id": G,
                "type": 4,
                "name": "Category",
                "parent_id": None,
                "permission_overwrites": [],
            }
        ]
        api.errors["create_channel"] = error
        guild = api.get_guild(G).value
        guild["roles"][0]["id"] = G
        api.get_guild = lambda g: Ok(guild)

        class Client(ChannelFakeClient):
            def fetch_channel_plan(
                self,
                scope_kind: str,
                scope_id: int,
                category_id: str | None = None,
                *,
                job_id: str | None = None,
            ) -> ChannelPlan:
                return channels_service.channel_plan(
                    (scope_kind, scope_id), category_id
                )

            def post_record_updates(
                self, updates: list[RecordUpdate]
            ) -> RecordUpdateResponse:
                return channels_service.record_update(updates)

            def fetch_due_cleanup(self) -> DueCleanup:
                return channels_service.due_cleanup(timezone.now())

            def release_cleanup(self, lease_id: str) -> None:
                channels_service.release_cleanup(lease_id)

            def post_job(self, job_id: str, update: JobUpdate) -> bool:
                return jobs.update_job(job_id, update)

            def check_write_fence(self, request: WriteFenceRequest) -> bool:
                return True

        client = Client(ChannelPlan(available=False))
        for _ in range(2):
            job_id = self.accepted(self.create())
            ids = list(
                DiscordManagedChannel.objects.filter(
                    tournament=self.tournament
                ).values_list("pk", flat=True)
            )
            result = channel_tasks.run_create(
                job_id,
                "tournament",
                self.tournament.pk,
                CATEGORY,
                ids,
                False,
                client=client,
                api=api,
            )
            self.assertEqual(result.error, None)
            DiscordManagedChannel.objects.filter(tournament=self.tournament).update(
                claimed_at=timezone.now() - timedelta(hours=1)
            )
            channel_tasks.run_cleanup(client=client, api=api)
        self.assertEqual(len(api.names("create_channel")), 1)
        self.assertEqual(
            DiscordManagedChannel.objects.filter(tournament=self.tournament).count(), 1
        )
        self.assertEqual(
            set(
                DiscordManagedChannel.objects.filter(
                    tournament=self.tournament
                ).values_list("state", flat=True)
            ),
            {"creating"},
        )
