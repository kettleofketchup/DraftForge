"""Team-draft timer lifecycle: helpers, endpoints, pick matrix, undo, auto-pause, tick payload."""

import asyncio
import threading
import time
from datetime import timedelta
from typing import Any
from unittest.mock import PropertyMock, patch

import redis
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import ResolverMatch, re_path, resolve, reverse
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from backend import asgi
from discordbot.activity_auth import ActivitySocketMiddleware
from draft.consumers.team import DraftConsumer
from draft.models import Draft, DraftEvent, DraftOptions, TeamDraftState
from draft.services import team as teamdraft
from draft.tasks import draft_tick
from draft.tasks import team_tick as teamdraft_tick
from draft.tasks.draft_tick import (
    TickDriver,
    captain_channel_key,
    conn_count_key,
    evaluate_client_pick_time,
    get_redis_client,
    heartbeat_key,
    registry_for,
)
from draft.tests.team_fixtures import TimedDraftFixture
from draft.tests.ws_helpers import (
    assert_no_frame_except_ping,
    disconnect_and_wait,
    read_until_type,
)
from tests.legacy_team_data import legacy_round_choice
from tests.test_teamdraft import expire_draft_clock, stale_draft_heartbeat
from tournament.models import Team


class LifecycleHelperTests(TestCase):
    def setUp(self):
        self.fx = TimedDraftFixture()

    def test_team_payload_denormalises_with_role_prefix(self):
        team = self.fx.teams[0]
        p = teamdraft.team_payload(team, "skipped")
        self.assertEqual(
            set(p),
            {
                "skipped_captain_id",
                "skipped_captain_name",
                "skipped_captain_avatar_url",
                "skipped_team_id",
                "skipped_team_name",
            },
        )
        self.assertEqual(p["skipped_captain_id"], team.captain.pk)
        self.assertEqual(teamdraft.team_payload(None)["captain_id"], None)

    def test_emit_event_broadcasts_only_after_commit(self):
        with patch("draft.services.team_broadcast.broadcast_event") as mock_bc:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                ev = teamdraft.emit_event(
                    self.fx.draft,
                    "captain_ready",
                    teamdraft.team_payload(self.fx.teams[0]),
                )
                mock_bc.assert_not_called()
            self.assertEqual(len(callbacks), 1)
            mock_bc.assert_called_once_with(ev)
        self.assertEqual(
            ev.payload["pick_number"], 1, "emit_event fills the common pick_number"
        )

    def test_start_draft_arms_first_round_and_emits_round_started(self):
        now = timezone.now()
        with self.captureOnCommitCallbacks(execute=True):
            rnd = self.fx.start(now=now)
        self.fx.draft.refresh_from_db()
        self.assertEqual(self.fx.draft.state, TeamDraftState.DRAFTING)
        self.assertEqual(rnd.started_at, now)
        self.assertEqual(rnd.grace_time_ms, 30000)
        self.assertTrue(self.fx.draft.clock_armed)
        ev = self.fx.events("round_started").get()
        self.assertEqual(ev.payload["pick_number"], 1)
        self.assertEqual(ev.payload["reserve_ms"], 30000)
        self.assertEqual(ev.payload["captain_id"], rnd.captain_id)

    def test_activate_round_while_paused_leaves_started_at_null(self):
        self.fx.start()
        self.fx.draft.state = TeamDraftState.PAUSED
        self.fx.draft.save()
        rnd = self.fx.round(2)
        rnd.skip_count = 2
        rnd.save()
        teamdraft.activate_round(
            self.fx.draft, rnd, self.fx.options, now=timezone.now(), armed=False
        )
        rnd.refresh_from_db()
        self.assertIsNone(rnd.started_at)
        self.assertEqual(rnd.skip_count, 2, "activation never resets cumulative fields")
        self.assertFalse(
            self.fx.events("round_started").filter(payload__pick_number=2).exists()
        )

    def test_record_pick_timing_is_cumulative_and_debits_reserve_past_grace(self):
        rnd = self.fx.start()
        team = self.fx.team_of(rnd.captain)
        rnd.pick_duration_ms, rnd.reserve_used_ms = 1000, 0
        teamdraft.record_pick_timing(
            rnd,
            team,
            completed_at=rnd.started_at + timedelta(seconds=35),
            effective_pick_time=rnd.started_at + timedelta(seconds=35),
        )
        rnd.refresh_from_db()
        team.refresh_from_db()
        self.assertEqual(rnd.pick_duration_ms, 36000)
        self.assertEqual(rnd.reserve_used_ms, 5000)
        self.assertEqual(team.draft_reserve_ms, 25000)
        self.assertIsNotNone(rnd.completed_at)

    def test_record_pick_timing_noop_when_unarmed(self):
        rnd = self.fx.round(1)
        team = self.fx.team_of(rnd.captain)
        teamdraft.record_pick_timing(
            rnd, team, completed_at=timezone.now(), effective_pick_time=timezone.now()
        )
        rnd.refresh_from_db()
        self.assertIsNone(rnd.pick_duration_ms)
        self.assertIsNone(rnd.completed_at)

    def test_record_pick_timing_after_timeout_only_sets_completed_at(self):
        rnd = self.fx.start()
        team = self.fx.team_of(rnd.captain)
        rnd.pick_duration_ms, rnd.reserve_used_ms, rnd.timed_out_at = (
            61000,
            30000,
            timezone.now(),
        )
        rnd.save()
        team.draft_reserve_ms = 0
        team.save()
        teamdraft.record_pick_timing(
            rnd,
            team,
            completed_at=timezone.now(),
            effective_pick_time=rnd.started_at + timedelta(seconds=90),
        )
        rnd.refresh_from_db()
        team.refresh_from_db()
        self.assertEqual(
            (rnd.pick_duration_ms, rnd.reserve_used_ms, team.draft_reserve_ms),
            (61000, 30000, 0),
        )
        self.assertIsNotNone(rnd.completed_at)

    def test_record_pick_timing_caps_debit_at_pool_and_falls_back_for_null_pool(self):
        rnd = self.fx.start()
        team = self.fx.team_of(rnd.captain)
        team.draft_reserve_ms = None
        teamdraft.record_pick_timing(
            rnd,
            team,
            completed_at=timezone.now(),
            effective_pick_time=rnd.started_at + timedelta(seconds=90),
            default_reserve_ms=30000,
        )
        rnd.refresh_from_db()
        team.refresh_from_db()
        self.assertEqual((rnd.reserve_used_ms, team.draft_reserve_ms), (30000, 0))

    def test_start_draft_seeds_null_reserve_pools(self):
        Team.objects.filter(tournament=self.fx.tournament).update(draft_reserve_ms=None)
        with self.captureOnCommitCallbacks(execute=True):
            self.fx.start()
        self.assertEqual(
            set(
                Team.objects.filter(tournament=self.fx.tournament).values_list(
                    "draft_reserve_ms", flat=True
                )
            ),
            {30000},
        )
        self.assertEqual(
            self.fx.events("round_started").get().payload["reserve_ms"], 30000
        )

    def test_advance_after_pick_while_paused_activates_unarmed_with_grace(self):
        rnd = self.fx.start()
        nxt = self.fx.round(2)
        nxt.timed_out_at = timezone.now()
        nxt.save()
        legacy_round_choice(rnd, self.fx.players[0])
        self.fx.draft.state = TeamDraftState.PAUSED
        self.fx.draft.save()
        with self.captureOnCommitCallbacks(execute=True):
            got = teamdraft.advance_after_pick(
                self.fx.draft, self.fx.options, now=timezone.now(), activate=True
            )
        got.refresh_from_db()
        self.assertEqual(
            (got.pick_number, got.started_at, got.grace_time_ms, got.timed_out_at),
            (2, None, 30000, None),
        )
        self.assertFalse(
            self.fx.events("round_started").filter(payload__pick_number=2).exists()
        )

    def test_evaluate_client_pick_time_rejects_future_and_stale(self):
        now = timezone.now()
        kw = {"system": "teamdraft", "subsystem": "timer"}
        self.assertEqual(
            evaluate_client_pick_time(now, now + timedelta(seconds=1), 1, **kw)[1],
            "server_now",
        )
        self.assertEqual(
            evaluate_client_pick_time(now, now - timedelta(seconds=3), 1, **kw)[1],
            "server_now",
        )
        self.assertEqual(
            evaluate_client_pick_time(now, now - timedelta(seconds=1), 1, **kw)[1],
            "client",
        )

    def test_evaluate_client_pick_time_tags_logs_with_caller_taxonomy(self):
        now = timezone.now()
        with patch("draft.tasks.draft_tick.log") as mock_log:
            evaluate_client_pick_time(
                now,
                now + timedelta(seconds=1),
                1,
                system="teamdraft",
                subsystem="timer",
            )
        kwargs = mock_log.warning.call_args.kwargs
        self.assertEqual(
            (mock_log.warning.call_args.args[0], kwargs["system"], kwargs["subsystem"]),
            ("pick_time_in_future", "teamdraft", "timer"),
        )


class EndpointTestBase(TestCase):
    def setUp(self):
        self.fx = TimedDraftFixture()
        self.client = APIClient()

    def post(self, user, path, body=None):
        self.client.force_authenticate(user)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                f"/api/draft/{self.fx.draft.pk}/{path}/", body or {}, format="json"
            )

    def armed(self, path="start", user=None):
        """POST start/ or resume/ with the real broadcaster patched out (no tick thread from inside a TestCase)."""
        with patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True):
            return self.post(user or self.fx.staff, path)


EXPECTED_API_ROOT_KEYS: frozenset[str] = frozenset(
    {
        "claim-requests",
        "draftrounds",
        "drafts",
        "games",
        "leagues",
        "organizations",
        "teams",
        "tournaments",
        "tournaments-basic",
        "tournaments-list",
        "users",
    }
)

TEAM_HTTP_ROUTES: tuple[tuple[str, str, str | None, str], ...] = (
    (
        "/api/draft/get-style-mmrs",
        "draft.views.team_setup",
        "get-draft-style-mmrs",
        "get_draft_style_mmrs",
    ),
    ("/api/draft/register", "draft.views.team_api", None, "DraftCreateView"),
    ("/api/draftround/register", "draft.views.team_api", None, "DraftRoundCreateView"),
    (
        "/api/tournaments/init-draft",
        "draft.views.team_setup",
        "init-draft",
        "generate_draft_rounds",
    ),
    (
        "/api/tournaments/draft-rebuild",
        "draft.views.team_setup",
        "draft-rebuild",
        "rebuild_team",
    ),
    (
        "/api/tournaments/pick_player",
        "draft.views.team_picks",
        "pick_player",
        "pick_player_for_round",
    ),
    (
        "/api/tournaments/undo-pick",
        "draft.views.team_picks",
        "undo-pick",
        "undo_last_pick",
    ),
    (
        "/api/draft/1/ready/",
        "draft.views.team",
        "teamdraft_ready",
        "teamdraft_set_ready",
    ),
    ("/api/draft/1/start/", "draft.views.team", "teamdraft_start", "teamdraft_start"),
    ("/api/draft/1/pause/", "draft.views.team", "teamdraft_pause", "teamdraft_pause"),
    (
        "/api/draft/1/resume/",
        "draft.views.team",
        "teamdraft_resume",
        "teamdraft_resume",
    ),
    ("/api/drafts/", "draft.views.team_api", "drafts-list", "DraftView"),
    ("/api/drafts/1/", "draft.views.team_api", "drafts-detail", "DraftView"),
    ("/api/drafts.json", "draft.views.team_api", "drafts-list", "DraftView"),
    ("/api/drafts/1.json", "draft.views.team_api", "drafts-detail", "DraftView"),
    ("/api/draftrounds/", "draft.views.team_api", "draftrounds-list", "DraftRoundView"),
    (
        "/api/draftrounds/1/",
        "draft.views.team_api",
        "draftrounds-detail",
        "DraftRoundView",
    ),
    (
        "/api/draftrounds.json",
        "draft.views.team_api",
        "draftrounds-list",
        "DraftRoundView",
    ),
    (
        "/api/draftrounds/1.json",
        "draft.views.team_api",
        "draftrounds-detail",
        "DraftRoundView",
    ),
)


def _websocket_route(path: str) -> Any:
    router: Any = asgi.application.application_mapping["websocket"]
    while not isinstance(router, URLRouter):
        router = getattr(router, "inner", None) or router.application
    for route in router.routes:
        if route.pattern.match(path):
            return route.callback
    return None


def _view_target(match: ResolverMatch) -> tuple[str, str]:
    view = getattr(match.func, "cls", None) or getattr(match.func, "view_class", None)
    if view is not None:
        return view.__module__, view.__name__
    return match.func.__module__, match.func.__name__


class RouteResolutionTests(TestCase):
    def test_hero_and_team_routes_resolve_to_their_own_views(self):
        for path in (
            "/api/herodraft/1/set-ready/",
            "/api/herodraft/1/pause/",
            "/api/herodraft/1/resume/",
        ):
            self.assertEqual(resolve(path).func.__module__, "draft.views.hero", path)

    def test_team_http_routes_resolve_with_unchanged_names(self) -> None:
        for path, module, url_name, view in TEAM_HTTP_ROUTES:
            match = resolve(path)
            self.assertEqual(_view_target(match), (module, view), path)
            self.assertEqual(match.url_name, url_name, path)

    def test_team_draft_sockets_route_to_draft_consumer(self) -> None:
        plain = _websocket_route("api/draft/1/")
        self.assertEqual(
            (plain.consumer_class.__module__, plain.consumer_class.__name__),
            ("draft.consumers.team", "DraftConsumer"),
        )
        activity = _websocket_route("api/discord/activity/team-draft/1/")
        self.assertIsInstance(activity, ActivitySocketMiddleware)
        self.assertEqual(activity.kind, "team")
        self.assertEqual(
            (
                activity.app.consumer_class.__module__,
                activity.app.consumer_class.__name__,
            ),
            ("draft.consumers.team", "DraftConsumer"),
        )
        tournament = _websocket_route("api/tournament/1/")
        self.assertEqual(tournament.consumer_class.__module__, "tournament.consumers")

    def test_api_root_lists_draft_routers(self) -> None:
        response = APIClient().get("/api/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(frozenset(response.json()), EXPECTED_API_ROOT_KEYS)

    def test_moved_and_interleaved_routes_resolve(self) -> None:
        self.assertEqual(
            resolve("/api/games/1/lobby/").func.__module__.split(".")[0], "lobby"
        )
        for path, module in (
            (
                "/api/internal/tournaments/auto-herodraft-games/",
                "draft.views.hero_internal",
            ),
            ("/api/internal/games/1/create-herodraft/", "draft.views.hero_internal"),
            ("/api/herodraft/1/ssr/", "draft.views.hero_ssr"),
            ("/api/games/1/create-herodraft/", "draft.views.hero"),
        ):
            self.assertEqual(resolve(path).func.__module__, module, path)
        self.assertEqual(reverse("herodraft_ssr", args=[1]), "/api/herodraft/1/ssr/")
        self.assertEqual(reverse("get_herodraft", args=[1]), "/api/herodraft/1/")


class ReadyEndpointTests(EndpointTestBase):
    def test_captain_toggles_ready_and_unready(self):
        cap = self.fx.captains[0]
        r = self.post(cap, "ready", {"ready": True})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(Team.objects.get(pk=self.fx.team_of(cap).pk).draft_is_ready)
        self.assertEqual(
            self.fx.events("captain_ready").get().payload["captain_id"], cap.pk
        )
        r = self.post(cap, "ready", {"ready": False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.fx.events("captain_unready").count(), 1)
        self.fx.draft.refresh_from_db()
        self.assertEqual(
            self.fx.draft.state, TeamDraftState.PENDING, "ready never starts the draft"
        )

    def test_all_ready_does_not_start_draft(self):
        for cap in self.fx.captains:
            self.post(cap, "ready", {"ready": True})
        self.fx.draft.refresh_from_db()
        self.assertEqual(self.fx.draft.state, TeamDraftState.PENDING)

    def test_spectator_and_staff_cannot_ready(self):
        self.assertEqual(
            self.post(self.fx.players[0], "ready", {"ready": True}).status_code, 403
        )
        self.assertEqual(
            self.post(self.fx.staff, "ready", {"ready": True}).status_code, 403
        )
        self.assertFalse(self.fx.events("captain_ready").exists())

    def test_ready_outside_pending_is_400(self):
        self.armed()
        r = self.post(self.fx.captains[0], "ready", {"ready": True})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "wrong_state")


class StartEndpointTests(EndpointTestBase):
    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    def test_start_all_ready_emits_started_by_staff(self, mock_start):
        for cap in self.fx.captains:
            self.post(cap, "ready", {"ready": True})
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 200, r.data)
        self.fx.draft.refresh_from_db()
        self.assertEqual(self.fx.draft.state, TeamDraftState.DRAFTING)
        self.assertTrue(self.fx.draft.clock_armed)
        ev = self.fx.events("draft_started_by_staff").get()
        self.assertEqual(ev.payload["actor_id"], self.fx.staff.pk)
        self.assertFalse(self.fx.events("draft_force_started").exists())
        self.assertEqual(self.fx.events("round_started").count(), 1)
        mock_start.assert_called_once()
        self.assertEqual(mock_start.call_args.args[1], self.fx.draft.pk)

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    def test_force_start_lists_not_ready_and_arms_first_round(self, mock_start):
        self.post(self.fx.captains[0], "ready", {"ready": True})
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 200, r.data)
        ev = self.fx.events("draft_force_started").get()
        self.assertEqual(
            {x["captain_id"] for x in ev.payload["not_ready"]},
            {c.pk for c in self.fx.captains[1:]},
        )
        self.assertEqual(
            set(ev.payload["not_ready"][0]),
            {"team_id", "team_name", "captain_id", "captain_name"},
        )
        self.fx.draft.refresh_from_db()
        self.assertIsNotNone(self.fx.draft.active_round.started_at)

    def test_start_pending_without_rounds_is_400(self):
        self.fx.draft.draft_rounds.all().delete()
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "wrong_state")
        self.fx.draft.refresh_from_db()
        self.assertEqual(self.fx.draft.state, TeamDraftState.PENDING)

    def test_captain_cannot_start(self):
        self.assertEqual(self.post(self.fx.captains[0], "start").status_code, 403)

    def test_start_with_timer_disabled_is_400(self):
        DraftOptions.ensure_for(self.fx.tournament, timer_enabled=False)
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "timer_disabled")

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    def test_start_arms_legacy_unarmed_drafting_draft(self, mock_start):
        self.fx.draft.state = TeamDraftState.DRAFTING
        self.fx.draft.save()
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 200, r.data)
        self.fx.draft.refresh_from_db()
        self.assertTrue(self.fx.draft.clock_armed)
        self.assertEqual(self.fx.events("round_started").count(), 1)
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data["code"], "already_armed")

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    def test_start_seeds_null_reserve_pools(self, mock_start):
        self.fx.draft.state = TeamDraftState.DRAFTING
        self.fx.draft.save()
        Team.objects.filter(tournament=self.fx.tournament).update(draft_reserve_ms=None)
        r = self.post(self.fx.staff, "start")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(
            set(
                Team.objects.filter(tournament=self.fx.tournament).values_list(
                    "draft_reserve_ms", flat=True
                )
            ),
            {30000},
        )
        self.assertEqual(
            self.fx.events("round_started").get().payload["reserve_ms"], 30000
        )


class PauseResumeEndpointTests(EndpointTestBase):
    def setUp(self):
        super().setUp()
        self.armed()

    def test_captain_pause_then_staff_resume_pushes_started_at(self):
        rnd = self.fx.draft.active_round
        started = rnd.started_at
        r = self.post(self.fx.captains[2], "pause")
        self.assertEqual(r.status_code, 200, r.data)
        self.fx.draft.refresh_from_db()
        self.assertEqual(self.fx.draft.state, TeamDraftState.PAUSED)
        self.assertTrue(self.fx.draft.is_manual_pause)
        ev = self.fx.events("draft_paused").get()
        self.assertEqual(ev.payload["reason"], "manual")
        self.assertEqual(ev.payload["paused_by_id"], self.fx.captains[2].pk)
        self.assertEqual(ev.payload["captain_id"], rnd.captain_id)
        self.assertEqual(ev.payload["pick_number"], 1)

        with patch(
            "draft.tasks.draft_tick.start_tick_broadcaster", return_value=True
        ) as mock_start:
            r = self.post(self.fx.staff, "resume")
        self.assertEqual(r.status_code, 200, r.data)
        self.fx.draft.refresh_from_db()
        rnd.refresh_from_db()
        self.assertEqual(self.fx.draft.state, TeamDraftState.RESUMING)
        self.assertIsNone(self.fx.draft.paused_at)
        self.assertFalse(self.fx.draft.is_manual_pause)
        self.assertGreaterEqual(rnd.started_at - started, timedelta(seconds=3))
        self.assertEqual(
            self.fx.events("draft_resumed").get().payload["resumed_by_id"],
            self.fx.staff.pk,
        )
        mock_start.assert_called_once()

    def test_resume_with_null_started_at_sets_resuming_until(self):
        self.post(self.fx.staff, "pause")
        rnd = self.fx.draft.active_round
        rnd.started_at = None
        rnd.save()
        with patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True):
            r = self.post(self.fx.staff, "resume")
        self.assertEqual(r.status_code, 200, r.data)
        self.fx.draft.refresh_from_db()
        rnd.refresh_from_db()
        self.assertEqual(rnd.started_at, self.fx.draft.resuming_until)

    def test_resume_fills_missing_grace(self):
        self.post(self.fx.staff, "pause")
        rnd = self.fx.draft.active_round
        rnd.grace_time_ms = None
        rnd.save()
        self.assertEqual(self.armed("resume").status_code, 200)
        rnd.refresh_from_db()
        self.assertEqual(rnd.grace_time_ms, 30000)

    def test_pause_during_resuming_is_400(self):
        self.post(self.fx.staff, "pause")
        with patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True):
            self.post(self.fx.staff, "resume")
        r = self.post(self.fx.staff, "pause")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "clock_not_running")

    def test_resume_while_drafting_is_400(self):
        r = self.post(self.fx.staff, "resume")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "clock_not_running")

    def test_pause_unarmed_draft_is_400(self):
        rnd = self.fx.draft.active_round
        rnd.started_at = None
        rnd.save()
        self.assertEqual(self.post(self.fx.captains[0], "pause").status_code, 400)

    def test_spectator_cannot_pause_or_resume(self):
        self.assertEqual(self.post(self.fx.players[0], "pause").status_code, 403)
        self.post(self.fx.staff, "pause")
        self.assertEqual(self.post(self.fx.players[0], "resume").status_code, 403)


class PickMatrixTests(EndpointTestBase):
    def start(self):
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return self.fx.start()

    def test_pending_rejects_captain_and_staff(self):
        rnd = self.fx.round(1)
        for actor in (rnd.captain, self.fx.staff):
            r = self.fx.pick(rnd, actor)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.data["code"], "draft_not_accepting_picks")

    def test_drafting_captain_non_active_round_is_409_with_active_pick_number(self):
        self.start()
        rnd3 = self.fx.round(3)
        r = self.fx.pick(rnd3, rnd3.captain)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data["code"], "not_active_round")
        self.assertEqual(r.data["active_pick_number"], 1)
        r = self.fx.pick(rnd3, self.fx.staff)
        self.assertEqual(r.data["code"], "not_active_round")

    def test_paused_staff_picks_active_round_and_next_starts_unarmed(self):
        rnd = self.start()
        self.fx.draft.state = TeamDraftState.PAUSED
        self.fx.draft.paused_at = timezone.now()
        self.fx.draft.save()
        self.assertEqual(self.fx.pick(rnd, rnd.captain).status_code, 403)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.fx.pick(rnd, self.fx.staff)
        self.assertEqual(r.status_code, 201, r.data)
        nxt = self.fx.draft.active_round
        self.assertEqual(nxt.pick_number, 2)
        self.assertIsNone(nxt.started_at)
        self.assertEqual(
            nxt.grace_time_ms, 30000, "next round really activated (unarmed)"
        )
        self.assertIsNone(nxt.timed_out_at)
        self.assertEqual(
            self.fx.events("round_started").filter(payload__pick_number=2).count(), 0
        )

    def test_resume_after_paused_staff_pick_arms_round_with_grace(self):
        active = self.start()
        self.assertEqual(self.post(self.fx.staff, "pause").status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.fx.pick(active, self.fx.staff).status_code, 201)
        self.assertEqual(self.armed("resume").status_code, 200)
        self.fx.draft.refresh_from_db()
        rnd = self.fx.draft.active_round
        self.assertEqual(
            (rnd.pick_number, rnd.started_at, rnd.grace_time_ms),
            (2, self.fx.draft.resuming_until, 30000),
        )

    def test_locked_pick_path_ignores_stale_cached_active_round(self):
        self.start()
        rnd3 = self.fx.round(3)
        with patch.object(
            Draft, "active_round", new_callable=PropertyMock, return_value=rnd3
        ):
            r = self.fx.pick(rnd3, rnd3.captain)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(
            (r.data["code"], r.data["active_pick_number"]), ("not_active_round", 1)
        )

    def test_resuming_and_completed_reject_everyone(self):
        rnd = self.start()
        for state in (TeamDraftState.RESUMING, TeamDraftState.COMPLETED):
            self.fx.draft.state = state
            self.fx.draft.save()
            self.assertEqual(self.fx.pick(rnd, self.fx.staff).status_code, 409)

    def test_untimed_draft_keeps_legacy_any_round_rule(self):
        fx = TimedDraftFixture(timer_enabled=False, prefix="legacy")
        rnd5 = fx.round(5)
        with self.captureOnCommitCallbacks(execute=True):
            r = fx.pick(rnd5, rnd5.captain)
        self.assertEqual(r.status_code, 201, r.data)
        rnd5.refresh_from_db()
        self.assertIsNone(rnd5.completed_at)
        self.assertIsNone(rnd5.pick_duration_ms)
        fx.draft.refresh_from_db()
        self.assertEqual(fx.draft.state, TeamDraftState.DRAFTING)

    def test_broadcasts_are_deferred_to_commit(self):
        rnd = self.start()
        with patch("draft.services.team_broadcast.broadcast_event") as mock_bc:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                self.assertEqual(self.fx.pick(rnd, rnd.captain).status_code, 201)
                mock_bc.assert_not_called()
            for cb in callbacks:
                cb()
            types = [c.args[0].event_type for c in mock_bc.call_args_list]
            self.assertEqual(types, ["player_picked", "round_started"])


class PickTimingTests(TestCase):
    def setUp(self):
        self.fx = TimedDraftFixture(grace_time_ms=1000, reserve_time_ms=5000)
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.rnd = self.fx.start(now=timezone.now() - timedelta(seconds=3))

    def test_pick_records_duration_and_debits_reserve_then_activates_next(self):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.fx.pick(self.rnd, self.rnd.captain)
        self.assertEqual(r.status_code, 201, r.data)
        self.rnd.refresh_from_db()
        self.assertGreaterEqual(self.rnd.pick_duration_ms, 3000)
        self.assertGreaterEqual(self.rnd.reserve_used_ms, 2000)
        self.assertIsNotNone(self.rnd.completed_at)
        team = Team.objects.get(pk=self.fx.team_of(self.rnd.captain).pk)
        self.assertLessEqual(team.draft_reserve_ms, 3000)
        nxt = self.fx.draft.active_round
        self.assertEqual(nxt.pick_number, 2)
        self.assertIsNotNone(nxt.started_at)
        self.assertEqual(nxt.grace_time_ms, 1000)
        self.assertTrue(
            self.fx.events("round_started").filter(payload__pick_number=2).exists()
        )

    def test_client_picked_at_within_window_is_honoured(self):
        early = (self.rnd.started_at + timedelta(milliseconds=500)).isoformat()
        with patch(
            "draft.views.team_picks.timezone.now",
            return_value=self.rnd.started_at + timedelta(seconds=1),
        ):
            with self.captureOnCommitCallbacks(execute=True):
                r = self.fx.pick(self.rnd, self.rnd.captain, client_picked_at=early)
        self.assertEqual(r.status_code, 201, r.data)
        self.rnd.refresh_from_db()
        self.assertEqual(self.rnd.pick_duration_ms, 500)
        self.assertEqual(self.rnd.reserve_used_ms, 0)

    def test_client_picked_at_in_future_or_stale_falls_back_to_server_time(self):
        for prefix, bad in (
            ("ctf", timezone.now() + timedelta(seconds=5)),
            ("cts", timezone.now() - timedelta(seconds=10)),
        ):
            fx = TimedDraftFixture(grace_time_ms=1000, prefix=prefix)
            with (
                patch(
                    "draft.tasks.draft_tick.start_tick_broadcaster", return_value=True
                ),
                self.captureOnCommitCallbacks(execute=True),
            ):
                rnd = fx.start(now=timezone.now() - timedelta(seconds=2))
            with self.captureOnCommitCallbacks(execute=True):
                r = fx.pick(rnd, rnd.captain, client_picked_at=bad.isoformat())
            self.assertEqual(r.status_code, 201, r.data)
            rnd.refresh_from_db()
            self.assertGreaterEqual(rnd.pick_duration_ms, 2000)

    def test_staff_pick_during_pause_charges_only_time_before_pause(self):
        fx = TimedDraftFixture(prefix="sp")
        now = timezone.now()
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            rnd = fx.start(now=now - timedelta(seconds=5))
        fx.draft.state = TeamDraftState.PAUSED
        fx.draft.paused_at = now - timedelta(seconds=4)
        fx.draft.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.pick(rnd, fx.staff).status_code, 201)
        rnd.refresh_from_db()
        self.assertGreaterEqual(rnd.pick_duration_ms, 1000)
        self.assertLessEqual(rnd.pick_duration_ms, 1500)
        self.assertEqual(rnd.reserve_used_ms, 0)

    def test_last_pick_completes_draft(self):
        fx = TimedDraftFixture(num_teams=1, prefix="one")
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fx.start()
        for n in range(1, 5):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(
                    fx.pick(fx.draft.active_round, fx.staff).status_code, 201
                )
        fx.draft.refresh_from_db()
        self.assertEqual(fx.draft.state, TeamDraftState.COMPLETED)
        self.assertEqual(fx.events("draft_completed").count(), 1)
        self.assertIsNone(fx.draft.active_round)


class UndoTests(TestCase):
    def armed_fixture(self, **kw: object) -> TimedDraftFixture:
        fx = TimedDraftFixture(**kw)
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fx.start()
        return fx

    def test_undo_emits_pick_undone_before_round_started(self) -> None:
        fx = self.armed_fixture(prefix="order")
        with self.captureOnCommitCallbacks(execute=True):
            fx.pick(fx.draft.active_round, fx.staff)
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fx.undo(fx.staff)
        types = list(
            DraftEvent.objects.nocache()
            .filter(draft=fx.draft)
            .order_by("pk")
            .values_list("event_type", flat=True)
        )
        self.assertEqual(types[-2:], ["pick_undone", "round_started"])

    def test_undo_on_pending_is_409(self) -> None:
        fx = TimedDraftFixture()
        r = fx.undo(fx.staff)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data["code"], "no_picks_to_undo")

    def test_snake_undo_keeps_next_round_captain(self) -> None:
        fx = self.armed_fixture()
        with self.captureOnCommitCallbacks(execute=True):
            fx.pick(fx.draft.active_round, fx.staff)
        rnd2_captain = fx.round(2).captain_id
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            r = fx.undo(fx.staff)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(fx.round(2).captain_id, rnd2_captain)
        self.assertIsNone(fx.round(2).started_at)
        rnd1 = fx.round(1)
        self.assertIsNone(rnd1.choice)
        self.assertIsNone(rnd1.completed_at)
        self.assertIsNotNone(
            rnd1.started_at, "re-armed because the undone pick was timed"
        )
        self.assertEqual(
            fx.events("round_started").filter(payload__pick_number=1).count(), 2
        )

    def test_untimed_undo_leaves_round_unarmed(self) -> None:
        fx = TimedDraftFixture(timer_enabled=False, prefix="untimed")
        with self.captureOnCommitCallbacks(execute=True):
            fx.pick(fx.round(1), fx.staff)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        self.assertIsNone(fx.round(1).started_at)
        self.assertFalse(fx.events("round_started").exists())

    def test_undo_last_pick_of_completed_timed_draft_restarts_clock(self) -> None:
        fx = self.armed_fixture(num_teams=1, prefix="done")
        for _ in range(4):
            with self.captureOnCommitCallbacks(execute=True):
                fx.pick(fx.draft.active_round, fx.staff)
        fx.draft.refresh_from_db()
        self.assertEqual(fx.draft.state, TeamDraftState.COMPLETED)
        with (
            patch(
                "draft.tasks.draft_tick.start_tick_broadcaster", return_value=True
            ) as mock_start,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        fx.draft.refresh_from_db()
        self.assertEqual(fx.draft.state, TeamDraftState.DRAFTING)
        self.assertTrue(fx.draft.clock_armed)
        mock_start.assert_called_once()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(
                fx.pick(
                    fx.draft.active_round, fx.draft.active_round.captain
                ).status_code,
                201,
            )

    def test_undo_completed_untimed_draft_is_drafting_unarmed(self) -> None:
        fx = TimedDraftFixture(timer_enabled=False, num_teams=1, prefix="udone")
        for _ in range(4):
            with self.captureOnCommitCallbacks(execute=True):
                fx.pick(fx.draft.active_round, fx.staff)
        with self.captureOnCommitCallbacks(execute=True):
            fx.undo(fx.staff)
        fx.draft.refresh_from_db()
        self.assertEqual(fx.draft.state, TeamDraftState.DRAFTING)
        self.assertFalse(fx.draft.clock_armed)

    def test_undo_does_not_refund_reserve(self) -> None:
        fx = self.armed_fixture(grace_time_ms=1000)
        rnd = fx.draft.active_round
        rnd.started_at = timezone.now() - timedelta(seconds=4)
        rnd.save()
        with self.captureOnCommitCallbacks(execute=True):
            fx.pick(rnd, fx.staff)
        team = Team.objects.get(pk=fx.team_of(rnd.captain).pk)
        spent = team.draft_reserve_ms
        self.assertLess(spent, 30000)
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fx.undo(fx.staff)
        self.assertEqual(Team.objects.get(pk=team.pk).draft_reserve_ms, spent)

    def test_undo_during_resuming_keeps_clock_armed(self) -> None:
        fx = self.armed_fixture(prefix="ur")
        with self.captureOnCommitCallbacks(execute=True):
            fx.pick(fx.draft.active_round, fx.staff)
        fx.draft.state = TeamDraftState.RESUMING
        fx.draft.resuming_until = timezone.now() + timedelta(seconds=3)
        fx.draft.save()
        with (
            patch(
                "draft.tasks.draft_tick.start_tick_broadcaster", return_value=True
            ) as mock_start,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        fx.draft.refresh_from_db()
        self.assertEqual(fx.draft.state, TeamDraftState.RESUMING)
        rnd1 = fx.round(1)
        self.assertEqual(rnd1.started_at, fx.draft.resuming_until)
        self.assertIsNone(fx.round(2).started_at)
        self.assertTrue(fx.draft.clock_armed)
        mock_start.assert_called_once()

    def test_undo_during_pause_leaves_round_unarmed_until_resume(self) -> None:
        fx = self.armed_fixture(prefix="up")
        with self.captureOnCommitCallbacks(execute=True):
            fx.pick(fx.draft.active_round, fx.staff)
        fx.draft.state = TeamDraftState.PAUSED
        fx.draft.paused_at = timezone.now()
        fx.draft.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        rnd1 = fx.round(1)
        self.assertEqual((rnd1.started_at, rnd1.grace_time_ms), (None, 30000))
        self.assertEqual(
            fx.events("round_started").filter(payload__pick_number=1).count(),
            1,
            "no new round_started while paused",
        )
        client = APIClient()
        client.force_authenticate(fx.staff)
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(
                client.post(
                    f"/api/draft/{fx.draft.pk}/resume/", {}, format="json"
                ).status_code,
                200,
            )
        fx.draft.refresh_from_db()
        self.assertEqual(fx.round(1).started_at, fx.draft.resuming_until)
        self.assertTrue(fx.draft.clock_armed)

    def test_directly_built_untimed_pending_draft_undo_after_pick_is_200(self) -> None:
        fx = TimedDraftFixture(timer_enabled=False, prefix="direct")
        fx.draft.state = (
            TeamDraftState.PENDING
        )  # models a Draft whose rounds were created without build_rounds
        fx.draft.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.pick(fx.round(1), fx.staff).status_code, 201)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        self.assertIsNone(fx.round(1).choice)


class TickPayloadTests(TestCase):
    def setUp(self):
        self.fx = TimedDraftFixture(reserve_time_ms=12000)
        self.r = get_redis_client()

    def tearDown(self):
        for cap in self.fx.captains:
            self.r.delete(heartbeat_key("teamdraft", self.fx.draft.pk, cap.pk))

    def test_unarmed_draft_has_no_payload(self):
        self.assertIsNone(
            teamdraft_tick.build_tick_payload(self.fx.draft, timezone.now(), self.r)
        )

    def test_drafting_payload_shape_and_heartbeat_derived_is_connected(self):
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            rnd = self.fx.start()
        cap0 = self.fx.captains[0]
        self.r.set(
            heartbeat_key("teamdraft", self.fx.draft.pk, cap0.pk), str(time.time())
        )
        self.r.set(
            heartbeat_key("teamdraft", self.fx.draft.pk, self.fx.captains[1].pk),
            str(time.time() - 20),
        )
        self.fx.teams[2].draft_is_connected = True
        self.fx.teams[2].save()
        now = timezone.now()
        p = teamdraft_tick.build_tick_payload(
            Draft.objects.get(pk=self.fx.draft.pk), now, self.r
        )
        self.assertEqual(p["type"], "draft.tick")
        self.assertEqual(
            set(p),
            {
                "type",
                "draft_state",
                "server_time",
                "resuming_until",
                "active_round_pk",
                "active_pick_number",
                "active_captain_id",
                "active_team_id",
                "round_started_at",
                "round_timed_out_at",
                "round_grace_time_ms",
                "teams",
            },
        )
        self.assertEqual(
            (p["draft_state"], p["server_time"], p["resuming_until"]),
            ("drafting", now.isoformat(), None),
        )
        self.assertEqual(
            (
                p["active_round_pk"],
                p["active_pick_number"],
                p["active_captain_id"],
                p["active_team_id"],
            ),
            (rnd.pk, 1, cap0.pk, self.fx.teams[0].pk),
        )
        self.assertEqual(p["round_started_at"], rnd.started_at.isoformat())
        self.assertEqual(
            (p["round_timed_out_at"], p["round_grace_time_ms"]), (None, 30000)
        )
        teams = {t["team_id"]: t for t in p["teams"]}
        self.assertEqual(
            set(teams[self.fx.teams[0].pk]),
            {"team_id", "captain_id", "reserve_ms", "is_connected", "is_ready"},
        )
        self.assertEqual(teams[self.fx.teams[0].pk]["reserve_ms"], 12000)
        self.assertTrue(teams[self.fx.teams[0].pk]["is_connected"])
        self.assertFalse(teams[self.fx.teams[1].pk]["is_connected"], "stale key")
        self.assertFalse(
            teams[self.fx.teams[2].pk]["is_connected"], "flag is not freshness"
        )

    def test_resuming_payload_keeps_anchors(self):
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.fx.start()
        self.fx.draft.state = TeamDraftState.RESUMING
        self.fx.draft.resuming_until = timezone.now() + timedelta(seconds=3)
        self.fx.draft.save()
        p = teamdraft_tick.build_tick_payload(
            Draft.objects.get(pk=self.fx.draft.pk), timezone.now(), self.r
        )
        self.assertEqual(p["draft_state"], "resuming")
        self.assertEqual(p["resuming_until"], self.fx.draft.resuming_until.isoformat())
        self.assertIsNotNone(p["round_started_at"])

    def test_should_continue_rules(self):
        self.assertEqual(
            teamdraft_tick.should_continue_ticking(self.fx.draft.pk),
            (False, "draft_state_pending"),
        )
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            rnd = self.fx.start()
        self.assertEqual(
            teamdraft_tick.should_continue_ticking(self.fx.draft.pk),
            (False, "no_connections"),
        )
        rnd.started_at = None
        rnd.save()
        self.assertEqual(
            teamdraft_tick.should_continue_ticking(self.fx.draft.pk),
            (False, "clock_unarmed"),
        )
        rnd.started_at = timezone.now()
        rnd.save()
        with patch("draft.tasks.team_tick.get_connection_count", return_value=1):
            self.assertEqual(
                teamdraft_tick.should_continue_ticking(self.fx.draft.pk), (True, "")
            )
        self.fx.draft.state = TeamDraftState.RESUMING
        self.fx.draft.save()
        self.assertEqual(
            teamdraft_tick.should_continue_ticking(self.fx.draft.pk), (True, "")
        )
        self.fx.draft.state = TeamDraftState.PAUSED
        self.fx.draft.save()
        self.assertEqual(
            teamdraft_tick.should_continue_ticking(self.fx.draft.pk),
            (False, "no_connections"),
        )
        with patch("draft.tasks.team_tick.get_connection_count", return_value=1):
            self.assertEqual(
                teamdraft_tick.should_continue_ticking(self.fx.draft.pk), (True, "")
            )
        self.assertEqual(
            teamdraft_tick.should_continue_ticking(999_999), (False, "draft_not_found")
        )

    def test_driver_satisfies_protocol(self):
        self.assertIsInstance(teamdraft_tick.TEAM_TICK_DRIVER, TickDriver)
        self.assertEqual(
            (
                teamdraft_tick.TEAM_TICK_DRIVER.prefix,
                teamdraft_tick.TEAM_TICK_DRIVER.system,
            ),
            ("teamdraft", "teamdraft"),
        )


class AutoPauseTests(TransactionTestCase):
    def setUp(self):
        self.fx = TimedDraftFixture(prefix="ap")
        self.r = get_redis_client()
        with patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True):
            self.rnd = self.fx.start()
        self.active_team = self.fx.team_of(self.rnd.captain)
        self.hb = heartbeat_key("teamdraft", self.fx.draft.pk, self.rnd.captain_id)

    def tearDown(self):
        self.r.delete(self.hb)

    def check(self):
        return async_to_sync(teamdraft_tick.check_captain_heartbeats)(self.fx.draft.pk)

    def state(self):
        return Draft.objects.get(pk=self.fx.draft.pk).state

    def test_never_connected_captain_does_not_pause_after_ten_ticks(self):
        for _ in range(10):
            self.assertIsNone(self.check())
        self.assertEqual(self.state(), TeamDraftState.DRAFTING)

    def test_connected_then_key_deleted_pauses_next_tick(self):
        self.active_team.draft_has_connected = True
        self.active_team.save()
        self.r.set(self.hb, str(time.time()))
        self.assertIsNone(self.check())
        self.r.delete(self.hb)
        self.assertEqual(self.check(), self.rnd.captain.username)
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        self.assertEqual(draft.state, TeamDraftState.PAUSED)
        self.assertFalse(draft.is_manual_pause)
        ev = self.fx.events("draft_paused").get()
        self.assertEqual(
            (
                ev.payload["reason"],
                ev.payload["paused_by_id"],
                ev.payload["captain_id"],
            ),
            ("captain_disconnected", None, self.rnd.captain_id),
        )

    def test_stale_key_past_nine_seconds_pauses(self):
        self.active_team.draft_has_connected = True
        self.active_team.save()
        self.r.set(self.hb, str(time.time() - 9.5))
        self.assertIsNotNone(self.check())
        self.assertEqual(self.state(), TeamDraftState.PAUSED)

    def test_other_captain_stale_never_pauses(self):
        other = self.fx.teams[2]
        other.draft_has_connected = True
        other.save()
        self.r.delete(heartbeat_key("teamdraft", self.fx.draft.pk, other.captain_id))
        self.assertIsNone(self.check())
        self.assertEqual(self.state(), TeamDraftState.DRAFTING)

    def test_paused_draft_announces_a_captain_going_stale(self):
        sent: list[dict] = []

        class Layer:
            async def group_send(self, group: str, message: dict) -> None:
                sent.append({"group": group, **message})

        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.PAUSED
        draft.save()
        self.r.set(self.hb, str(time.time()))
        self.addCleanup(teamdraft_tick._paused_freshness.pop, self.fx.draft.pk, None)
        freshness = async_to_sync(teamdraft_tick.broadcast_paused_freshness)
        with patch("draft.tasks.team_tick.get_channel_layer", return_value=Layer()):
            freshness(self.fx.draft.pk)
            sent.clear()
            freshness(self.fx.draft.pk)
            mine = [m for m in sent if m["captain_id"] == self.rnd.captain_id]
            self.assertEqual(mine, [])
            self.r.delete(self.hb)
            freshness(self.fx.draft.pk)
        self.assertEqual(
            [m for m in sent if m["captain_id"] == self.rnd.captain_id],
            [
                {
                    "group": f"draft_{self.fx.draft.pk}",
                    "type": "captain.heartbeat",
                    "captain_id": self.rnd.captain_id,
                    "fresh": False,
                }
            ],
        )

    def test_paused_draft_resends_stale_captains_every_pass(self) -> None:
        sent: list[dict] = []

        class Layer:
            async def group_send(self, group: str, message: dict) -> None:
                sent.append(message)

        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.PAUSED
        draft.save()
        self.r.delete(self.hb)
        self.addCleanup(teamdraft_tick._paused_freshness.pop, self.fx.draft.pk, None)
        freshness = async_to_sync(teamdraft_tick.broadcast_paused_freshness)
        with patch("draft.tasks.team_tick.get_channel_layer", return_value=Layer()):
            freshness(self.fx.draft.pk)
            freshness(self.fx.draft.pk)
        mine = [m["fresh"] for m in sent if m["captain_id"] == self.rnd.captain_id]
        self.assertEqual(mine, [False, False])

    def test_a_failed_freshness_send_is_logged_and_retried(self):
        sent: list[dict] = []
        failing = True

        class Layer:
            async def group_send(self, group: str, message: dict) -> None:
                if failing:
                    raise redis.ConnectionError("blip")
                sent.append(message)

        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.PAUSED
        draft.save()
        self.r.set(self.hb, str(time.time()))
        self.addCleanup(teamdraft_tick._paused_freshness.pop, self.fx.draft.pk, None)
        freshness = async_to_sync(teamdraft_tick.broadcast_paused_freshness)
        with (
            patch("draft.tasks.team_tick.get_channel_layer", return_value=Layer()),
            patch.object(teamdraft_tick.log, "error") as logged,
        ):
            freshness(self.fx.draft.pk)
            self.assertEqual(logged.call_args.args[0], "paused_freshness_send_failed")
            failing = False
            freshness(self.fx.draft.pk)
        self.assertIn(
            {
                "type": "captain.heartbeat",
                "captain_id": self.rnd.captain_id,
                "fresh": True,
            },
            sent,
        )

    def tick(self, driver: teamdraft_tick.TeamDraftTickDriver) -> tuple[bool, str]:
        keep_going = driver.should_continue(self.fx.draft.pk)
        for step in (
            driver.check_resume_countdown,
            driver.check_captain_heartbeats,
            driver.broadcast_tick,
            driver.check_timeout,
        ):
            async_to_sync(step)(self.fx.draft.pk)
        return keep_going

    def test_last_socket_leaving_still_pauses_after_the_grace_period(self):
        self.active_team.draft_has_connected = True
        self.active_team.save()
        self.r.set(self.hb, str(time.time()))
        driver = teamdraft_tick.TeamDraftTickDriver()
        self.addCleanup(driver.forget, self.fx.draft.pk)
        with (
            patch(
                "draft.tasks.team_tick.get_connection_count", return_value=0
            ) as count,
            patch("draft.tasks.team_tick.get_channel_layer", return_value=None),
        ):
            self.assertEqual(self.tick(driver), (True, ""))
            self.assertEqual(self.state(), TeamDraftState.DRAFTING)
            self.r.set(self.hb, str(time.time() - 9.5))
            self.assertEqual(self.tick(driver), (True, ""))
            self.assertEqual(self.state(), TeamDraftState.PAUSED)
            self.assertEqual(
                driver.should_continue(self.fx.draft.pk), (False, "no_connections")
            )
        count.assert_called()

    def test_no_connections_and_absent_active_captain_stops(self):
        self.assertFalse(self.active_team.draft_has_connected)
        with patch(
            "draft.tasks.team_tick.get_connection_count", return_value=0
        ) as count:
            self.assertEqual(
                teamdraft_tick.should_continue_ticking(self.fx.draft.pk),
                (False, "no_connections"),
            )
        count.assert_called()

    def test_a_timeout_check_far_from_due_takes_no_write_lock(self):
        self.assertTrue(Draft.objects.get(pk=self.fx.draft.pk).clock_armed)
        with patch.object(
            teamdraft_tick.transaction, "atomic", wraps=transaction.atomic
        ) as atomic:
            self.assertIsNone(
                async_to_sync(teamdraft_tick.check_timeout)(self.fx.draft.pk)
            )
        atomic.assert_not_called()

    def test_a_paused_tick_takes_no_write_lock_and_few_queries(self):
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.PAUSED
        draft.save()
        driver = teamdraft_tick.TeamDraftTickDriver()
        self.addCleanup(driver.forget, self.fx.draft.pk)
        with (
            patch("draft.tasks.team_tick.get_connection_count", return_value=1),
            patch("draft.tasks.team_tick.get_channel_layer", return_value=None),
            patch.object(
                teamdraft_tick.transaction, "atomic", wraps=transaction.atomic
            ) as atomic,
            CaptureQueriesContext(connection) as queries,
        ):
            for _ in range(6):
                self.assertEqual(self.tick(driver), (True, ""))
        atomic.assert_not_called()
        # One Draft read per tick, plus the freshness check (2 reads) every 3rd tick.
        self.assertLessEqual(len(queries), 6 + 2 * 2)

    def test_a_paused_loop_stops_once_nobody_is_connected(self):
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.PAUSED
        draft.save()
        driver = teamdraft_tick.TeamDraftTickDriver()
        with patch(
            "draft.tasks.team_tick.get_connection_count", return_value=0
        ) as count:
            self.assertEqual(
                driver.should_continue(self.fx.draft.pk), (False, "no_connections")
            )
        count.assert_called()

    def test_resume_countdown_locks_only_when_due(self):
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.RESUMING
        draft.resuming_until = timezone.now() + timedelta(seconds=30)
        draft.save()
        with patch.object(
            teamdraft_tick.transaction, "atomic", wraps=transaction.atomic
        ) as atomic:
            self.assertFalse(
                async_to_sync(teamdraft_tick.check_resume_countdown)(draft.pk)
            )
            atomic.assert_not_called()
            draft.resuming_until = timezone.now() - timedelta(seconds=1)
            draft.save()
            self.assertTrue(
                async_to_sync(teamdraft_tick.check_resume_countdown)(draft.pk)
            )
            atomic.assert_called_once()

    def test_a_drafting_tick_skips_the_paused_freshness_check(self):
        driver = teamdraft_tick.TeamDraftTickDriver()
        self.addCleanup(driver.forget, self.fx.draft.pk)
        with (
            patch("draft.tasks.team_tick.get_connection_count", return_value=1),
            patch("draft.tasks.team_tick.broadcast_paused_freshness") as freshness,
        ):
            self.tick(driver)
        freshness.assert_not_called()

    def test_the_loop_clears_paused_freshness_when_it_stops(self):
        draft_pk = self.fx.draft.pk
        teamdraft_tick._paused_freshness[draft_pk] = {self.rnd.captain_id: True}
        stop = threading.Event()
        with patch(
            "draft.tasks.team_tick.get_connection_count", return_value=0
        ) as count:
            async_to_sync(draft_tick.run_tick_loop)(
                teamdraft_tick.TEAM_TICK_DRIVER, draft_pk, stop
            )
        count.assert_called()
        self.assertNotIn(draft_pk, teamdraft_tick._paused_freshness)

    def test_unarmed_or_resuming_is_ignored(self):
        self.active_team.draft_has_connected = True
        self.active_team.save()
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.RESUMING
        draft.save()
        self.assertIsNone(self.check())
        draft.state = TeamDraftState.DRAFTING
        draft.save()
        self.rnd.started_at = None
        self.rnd.save()
        self.assertIsNone(self.check())
        self.assertEqual(self.state(), TeamDraftState.DRAFTING)

    def test_resume_countdown_flips_to_drafting_when_due(self):
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.RESUMING
        draft.resuming_until = timezone.now() + timedelta(seconds=2)
        draft.save()
        self.assertFalse(async_to_sync(teamdraft_tick.check_resume_countdown)(draft.pk))
        draft.resuming_until = timezone.now() - timedelta(milliseconds=10)
        draft.save()
        self.assertTrue(async_to_sync(teamdraft_tick.check_resume_countdown)(draft.pk))
        draft.refresh_from_db()
        self.assertEqual(
            (draft.state, draft.resuming_until), (TeamDraftState.DRAFTING, None)
        )

    def test_undo_during_resuming_keeps_loop_alive_through_countdown(self):
        self.assertEqual(self.fx.pick(self.rnd, self.fx.staff).status_code, 201)
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.RESUMING
        draft.resuming_until = timezone.now() + timedelta(seconds=3)
        draft.save()
        with patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True):
            self.assertEqual(self.fx.undo(self.fx.staff).status_code, 200)
        with patch("draft.tasks.team_tick.get_connection_count", return_value=1):
            self.assertEqual(
                teamdraft_tick.should_continue_ticking(draft.pk), (True, "")
            )
            draft.refresh_from_db()
            draft.resuming_until = timezone.now() - timedelta(milliseconds=10)
            draft.save()
            self.assertTrue(
                async_to_sync(teamdraft_tick.check_resume_countdown)(draft.pk)
            )
            self.assertEqual(
                teamdraft_tick.should_continue_ticking(draft.pk), (True, "")
            )
        draft.refresh_from_db()
        self.assertEqual(draft.state, TeamDraftState.DRAFTING)
        self.assertTrue(draft.clock_armed)


class DraftConsumerTimerTests(TransactionTestCase):
    def setUp(self):
        self.fx = TimedDraftFixture(prefix="ws")
        self.r = get_redis_client()
        self.cap = self.fx.captains[0]
        self._clear()

    def tearDown(self):
        self._clear()

    def _clear(self):
        self.r.delete(
            conn_count_key("teamdraft", self.fx.draft.pk),
            *(
                key
                for c in self.fx.captains
                for key in (
                    heartbeat_key("teamdraft", self.fx.draft.pk, c.pk),
                    captain_channel_key("teamdraft", self.fx.draft.pk, c.pk),
                    teamdraft_tick.captain_conn_key(self.fx.draft.pk, c.pk),
                )
            ),
        )

    def app(self):
        return URLRouter(
            [re_path(r"api/draft/(?P<draft_id>\d+)/$", DraftConsumer.as_asgi())]
        )

    async def connect(self, user):
        comm = WebsocketCommunicator(self.app(), f"/api/draft/{self.fx.draft.pk}/")
        comm.scope["user"] = user
        connected, _ = await comm.connect()
        self.assertTrue(connected)
        initial_state = await read_until_type(comm, "initial_state")
        initial_events = await read_until_type(comm, "initial_events")
        return comm, initial_state, initial_events

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    async def test_captain_connect_emits_event_and_sets_flags(self, mock_start):
        comm, _, _ = await self.connect(self.cap)
        frame = await read_until_type(comm, "draft_event")
        self.assertEqual(frame["event"]["event_type"], "captain_connected")
        self.assertEqual(frame["event"]["payload"]["captain_id"], self.cap.pk)
        self.assertTrue(frame["event"]["payload"]["is_active_captain"])
        team = await database_sync_to_async(Team.objects.get)(pk=self.fx.teams[0].pk)
        self.assertTrue(team.draft_is_connected)
        self.assertTrue(team.draft_has_connected)
        mock_start.assert_not_called()
        await comm.disconnect()

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    async def test_armed_draft_starts_team_driver(self, mock_start):
        await database_sync_to_async(self.fx.start)()
        comm, _, _ = await self.connect(self.fx.players[0])
        for _ in range(50):
            if mock_start.called:
                break
            await asyncio.sleep(0.05)
        mock_start.assert_called_once()
        self.assertIs(mock_start.call_args.args[0], teamdraft_tick.TEAM_TICK_DRIVER)
        await comm.disconnect()

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    async def test_unarmed_drafting_draft_starts_nothing(self, mock_start):
        draft = await database_sync_to_async(Draft.objects.get)(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.DRAFTING
        await database_sync_to_async(draft.save)()
        comm, _, _ = await self.connect(self.fx.players[0])
        mock_start.assert_not_called()
        await comm.disconnect()

    def _disconnected_count(self) -> int:
        return DraftEvent.objects.filter(
            draft_id=self.fx.draft.pk, event_type="captain_disconnected"
        ).count()

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    async def test_second_tab_closing_is_silent_last_tab_emits_disconnected(
        self, mock_start
    ):
        comm1, _, _ = await self.connect(self.cap)
        await read_until_type(comm1, "draft_event")
        comm2, _, _ = await self.connect(self.cap)
        await read_until_type(comm2, "draft_event")
        await read_until_type(comm1, "draft_event")
        await disconnect_and_wait(comm2)
        await assert_no_frame_except_ping(comm1, 1.0)
        count = await database_sync_to_async(self._disconnected_count)()
        self.assertEqual(count, 0)
        await disconnect_and_wait(comm1)
        count = await database_sync_to_async(self._disconnected_count)()
        self.assertEqual(count, 1)
        team = await database_sync_to_async(Team.objects.get)(pk=self.fx.teams[0].pk)
        self.assertFalse(team.draft_is_connected)
        self.assertTrue(team.draft_has_connected)

    async def test_draft_tick_frame_is_forwarded(self):
        comm, _, _ = await self.connect(self.fx.players[0])
        layer = get_channel_layer()
        await layer.group_send(
            f"draft_{self.fx.draft.pk}",
            {
                "type": "draft.tick",
                "draft_state": "drafting",
                "server_time": "t",
                "teams": [],
            },
        )
        frame = await read_until_type(comm, "draft_tick")
        self.assertEqual(
            frame,
            {
                "type": "draft_tick",
                "draft_state": "drafting",
                "server_time": "t",
                "teams": [],
            },
        )
        await comm.disconnect()

    async def test_initial_state_carries_captain_fresh(self):
        self.r.set(
            heartbeat_key("teamdraft", self.fx.draft.pk, self.cap.pk),
            str(time.time()),
        )
        comm, initial_state, _ = await self.connect(self.fx.players[0])
        fresh = initial_state["captain_fresh"]
        self.assertIs(fresh[str(self.cap.pk)], True)
        self.assertIs(fresh[str(self.fx.captains[1].pk)], False)
        await comm.disconnect()

    async def test_first_heartbeat_after_stale_broadcasts_captain_heartbeat(self):
        spectator, _, _ = await self.connect(self.fx.players[0])
        captain, _, _ = await self.connect(self.cap)
        await read_until_type(spectator, "draft_event")
        self.r.delete(heartbeat_key("teamdraft", self.fx.draft.pk, self.cap.pk))
        await captain.send_json_to({"type": "heartbeat"})
        frame = await read_until_type(spectator, "captain_heartbeat")
        self.assertEqual(
            frame,
            {"type": "captain_heartbeat", "captain_id": self.cap.pk, "fresh": True},
        )
        await spectator.disconnect()
        await captain.disconnect()

    async def test_captain_connecting_with_stale_key_broadcasts_captain_heartbeat(
        self,
    ):
        spectator, _, _ = await self.connect(self.fx.players[0])
        captain, _, _ = await self.connect(self.cap)
        frame = await read_until_type(spectator, "captain_heartbeat")
        self.assertEqual(
            frame,
            {"type": "captain_heartbeat", "captain_id": self.cap.pk, "fresh": True},
        )
        await spectator.disconnect()
        await captain.disconnect()

    async def _captain_freshness(self, comm: WebsocketCommunicator) -> bool:
        while True:
            frame = await read_until_type(comm, "captain_heartbeat")
            if frame["captain_id"] == self.cap.pk:
                return frame["fresh"]

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    async def test_paused_captain_reconnecting_then_going_stale_is_announced(
        self, mock_start
    ) -> None:
        await database_sync_to_async(self.fx.start)()
        draft = await database_sync_to_async(Draft.objects.get)(pk=self.fx.draft.pk)
        draft.state = TeamDraftState.PAUSED
        await database_sync_to_async(draft.save)()
        self.addCleanup(teamdraft_tick._paused_freshness.pop, self.fx.draft.pk, None)
        spectator, _, _ = await self.connect(self.fx.players[0])

        await teamdraft_tick.broadcast_paused_freshness(self.fx.draft.pk)
        self.assertFalse(await self._captain_freshness(spectator))

        captain, _, _ = await self.connect(self.cap)
        self.assertTrue(await self._captain_freshness(spectator))

        self.r.delete(heartbeat_key("teamdraft", self.fx.draft.pk, self.cap.pk))
        await teamdraft_tick.broadcast_paused_freshness(self.fx.draft.pk)
        self.assertFalse(await self._captain_freshness(spectator))
        await spectator.disconnect()
        await captain.disconnect()

    async def test_fresh_heartbeat_is_silent(self):
        captain, _, _ = await self.connect(self.cap)
        await read_until_type(captain, "draft_event")
        spectator, _, _ = await self.connect(self.fx.players[0])
        await captain.send_json_to({"type": "heartbeat"})
        await assert_no_frame_except_ping(spectator, 1.0)
        await spectator.disconnect()
        await captain.disconnect()

    async def test_conn_key_ttl_is_refreshed_by_heartbeat(self):
        comm, _, _ = await self.connect(self.cap)
        await read_until_type(comm, "draft_event")
        key = teamdraft_tick.captain_conn_key(self.fx.draft.pk, self.cap.pk)
        self.r.expire(key, 5)
        await comm.send_json_to({"type": "heartbeat"})
        for _ in range(50):
            if self.r.ttl(key) > 5:
                break
            await asyncio.sleep(0.05)
        self.assertGreater(self.r.ttl(key), 5)
        await comm.disconnect()

    @patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True)
    async def test_heartbeat_after_rebuild_restores_presence_and_auto_pause(
        self, mock_start
    ):
        comm, _, _ = await self.connect(self.cap)
        await read_until_type(comm, "draft_event")
        await database_sync_to_async(self.fx.draft.build_rounds)()
        team = await database_sync_to_async(Team.objects.get)(pk=self.fx.teams[0].pk)
        self.assertFalse(team.draft_has_connected)
        await comm.send_json_to({"type": "heartbeat"})
        for _ in range(50):
            team = await database_sync_to_async(Team.objects.get)(
                pk=self.fx.teams[0].pk
            )
            if team.draft_has_connected:
                break
            await asyncio.sleep(0.05)
        self.assertTrue(team.draft_has_connected and team.draft_is_connected)
        await database_sync_to_async(self.fx.draft.refresh_from_db)()
        await database_sync_to_async(self.fx.start)()
        self.r.delete(heartbeat_key("teamdraft", self.fx.draft.pk, self.cap.pk))
        self.assertEqual(
            await teamdraft_tick.check_captain_heartbeats(self.fx.draft.pk),
            self.cap.username,
        )
        draft = await database_sync_to_async(Draft.objects.get)(pk=self.fx.draft.pk)
        self.assertEqual(draft.state, TeamDraftState.PAUSED)
        await comm.disconnect()

    async def test_legacy_untimed_draft_disconnect_changes_nothing(self):
        fx = await database_sync_to_async(
            lambda: TimedDraftFixture(timer_enabled=False, prefix="wsl")
        )()
        cap = fx.captains[0]
        self.addCleanup(
            lambda: self.r.delete(
                conn_count_key("teamdraft", fx.draft.pk),
                heartbeat_key("teamdraft", fx.draft.pk, cap.pk),
                captain_channel_key("teamdraft", fx.draft.pk, cap.pk),
                teamdraft_tick.captain_conn_key(fx.draft.pk, cap.pk),
            )
        )
        comm = WebsocketCommunicator(self.app(), f"/api/draft/{fx.draft.pk}/")
        comm.scope["user"] = cap
        await comm.connect()
        await read_until_type(comm, "draft_event")
        await disconnect_and_wait(comm)
        draft = await database_sync_to_async(Draft.objects.get)(pk=fx.draft.pk)
        self.assertEqual(draft.state, TeamDraftState.DRAFTING)
        self.assertNotIn(fx.draft.pk, registry_for("teamdraft"))


@patch("tests.test_teamdraft.isTestEnvironment", return_value=True)
class TestEndpointTests(TestCase):
    def setUp(self):
        self.fx = TimedDraftFixture(prefix="te")
        with (
            patch("draft.tasks.draft_tick.start_tick_broadcaster", return_value=True),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.rnd = self.fx.start()
        self.factory = APIRequestFactory()
        self.r = get_redis_client()

    def call(self, view, body: dict):
        return view(
            self.factory.post("/", body, format="json"), draft_pk=self.fx.draft.pk
        )

    def test_expire_clock_backdates_started_at(self, _env):
        before = self.rnd.started_at
        r = self.call(expire_draft_clock, {"ms": 70000})
        self.assertEqual(r.status_code, 200, r.data)
        self.rnd.refresh_from_db()
        self.assertEqual(before - self.rnd.started_at, timedelta(milliseconds=70000))

    def test_stale_heartbeat_deletes_or_backdates_key(self, _env):
        cap = self.rnd.captain
        key = heartbeat_key("teamdraft", self.fx.draft.pk, cap.pk)
        self.r.set(key, str(time.time()))
        r = self.call(stale_draft_heartbeat, {"user_pk": cap.pk})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.r.get(key))
        self.call(stale_draft_heartbeat, {"user_pk": cap.pk, "mode": "backdate"})
        self.assertLess(float(self.r.get(key)), time.time() - 9)
        self.r.delete(key)

    def test_views_404_outside_test_environment(self, env):
        env.return_value = False
        self.assertEqual(self.call(expire_draft_clock, {"ms": 1000}).status_code, 404)
