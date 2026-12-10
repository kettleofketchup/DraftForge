from copy import deepcopy
from typing import Any, Literal
from unittest import mock

from django.test import SimpleTestCase

from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.server_management import move_tasks
from discordbot.server_management.constants import SERVER_MANAGEMENT_BITS
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.internal_schemas import LeaseResponse
from discordbot.server_management.internal_schemas_channels import (
    ChannelEpoch,
    ChannelPlan,
    ChannelPlanMember,
    ChannelPlanRecord,
    ChannelPlanTeam,
    JobUpdate,
    WriteFenceRequest,
)
from discordbot.server_management.schemas_channels import MoveOutcome

GUILD = "100000000000000081"
BOT = "100000000000000082"
BOT_ROLE = "100000000000000083"
CATEGORY = "100000000000000084"
TEAM_A = "100000000000000085"
TEAM_B = "100000000000000086"
LOBBY = "100000000000000087"
OUTSIDE = "100000000000000088"
OTHER_CATEGORY = "100000000000000089"
U1 = "200000000000000001"
U2 = "200000000000000002"
U3 = "200000000000000003"
STRANGER = "200000000000000099"


def _channel(
    channel_id: str,
    name: str,
    *,
    type: int = 2,
    parent_id: str | None = CATEGORY,
    overwrites: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": channel_id,
        "guild_id": GUILD,
        "type": type,
        "name": name,
        "parent_id": parent_id,
        "permission_overwrites": overwrites or [],
    }


def _deny_bot(bit: int) -> list[dict[str, Any]]:
    return [{"id": BOT_ROLE, "type": 0, "allow": "0", "deny": str(bit)}]


class FakeApi:
    def __init__(self) -> None:
        self.channels: list[dict[str, Any]] = [
            _channel(CATEGORY, "Tournament Category", type=4, parent_id=None),
            _channel(TEAM_A, "Team A"),
            _channel(TEAM_B, "Team B"),
            _channel(LOBBY, "Lobby"),
            _channel(OTHER_CATEGORY, "Other", type=4, parent_id=None),
            _channel(OUTSIDE, "General", parent_id=OTHER_CATEGORY),
        ]
        self.voice: dict[str, str] = {}
        self.voice_errors: dict[str, Err] = {}
        self.move_errors: dict[str, Err] = {}
        self.mute_errors: dict[str, Err] = {}
        self.calls: list[tuple[Any, ...]] = []

    def get_guild(self, g: str) -> Any:
        return Ok(
            {
                "id": g,
                "owner_id": "1",
                "roles": [
                    {
                        "id": g,
                        "name": "@everyone",
                        "position": 0,
                        "permissions": "0",
                        "managed": False,
                    },
                    {
                        "id": BOT_ROLE,
                        "name": "Bot",
                        "position": 10,
                        "permissions": str(SERVER_MANAGEMENT_BITS),
                        "managed": True,
                    },
                ],
            }
        )

    def get_bot_user(self, g: str) -> Any:
        return Ok({"id": BOT})

    def get_member(self, g: str, u: str) -> Any:
        return Ok({"user": {"id": BOT}, "roles": [BOT_ROLE]})

    def list_channels(self, g: str) -> Any:
        return Ok(deepcopy(self.channels))

    def get_channel(self, channel_id: str) -> Any:
        found = next((c for c in self.channels if c["id"] == channel_id), None)
        return Ok(deepcopy(found)) if found else Err(DiscordWriteError.not_found, 404)

    def get_voice_state(self, g: str, u: str) -> Any:
        self.calls.append(("get_voice_state", u))
        if err := self.voice_errors.get(u):
            return err
        if u in self.voice:
            return Ok({"user_id": u, "channel_id": self.voice[u]})
        return Err(DiscordWriteError.not_in_voice, 404, 10065)

    def move_member(self, g: str, u: str, channel_id: str | None, reason: str) -> Any:
        self.calls.append(("move_member", u, channel_id))
        if err := self.move_errors.get(u):
            return err
        self.voice[u] = channel_id or ""
        return Ok(None)

    def clear_server_mute(self, g: str, u: str, reason: str) -> Any:
        self.calls.append(("clear_server_mute", u))
        return self.mute_errors.get(u) or Ok(None)

    def named(self, name: str) -> list[tuple[Any, ...]]:
        return [c for c in self.calls if c[0] == name]


def _record(
    record_id: int, channel_id: str, *, team_pk: int | None, kind: str = "team_voice"
) -> ChannelPlanRecord:
    return ChannelPlanRecord(
        id=record_id,
        channel_id=channel_id,
        kind=kind,
        state="active",
        name=channel_id,
        guild_id=GUILD,
        parent_id=CATEGORY,
        team_pk=team_pk,
    )


def _plan(lobby: str | None = LOBBY, **overrides: Any) -> ChannelPlan:
    fields: dict[str, Any] = {
        "available": True,
        "guild_id": GUILD,
        "teams": [
            ChannelPlanTeam(
                team_pk=1,
                record_id=11,
                name="Team A",
                size=5,
                members=[
                    ChannelPlanMember(user_pk=1, discord_id=U1),
                    ChannelPlanMember(user_pk=2, discord_id=U2),
                ],
            ),
            ChannelPlanTeam(
                team_pk=2,
                record_id=12,
                name="Team B",
                size=5,
                members=[ChannelPlanMember(user_pk=3, discord_id=U3)],
            ),
        ],
        "records": [
            _record(11, TEAM_A, team_pk=1),
            _record(12, TEAM_B, team_pk=2),
        ],
        "managed_category_ids": [CATEGORY],
        "epoch": ChannelEpoch(org_id=1, management_id=1, guild_id=GUILD, generation=0),
        "lobby_channel_id": lobby,
    }
    fields.update(overrides)
    return ChannelPlan(**fields)


class FakeClient:
    fence_allowed = True

    def check_write_fence(self, request: WriteFenceRequest) -> bool:
        return self.fence_allowed

    def acquire_scope_lease(self, kind: str, pk: int) -> LeaseResponse:
        return LeaseResponse(acquired=True, lease_id="test-lease")

    def release_scope_lease(self, kind: str, pk: int, lease_id: str) -> None:
        pass

    def __init__(self, plan: ChannelPlan) -> None:
        self.plan = plan
        self.jobs: list[JobUpdate] = []
        self.plan_calls: list[str | None] = []

    def fetch_channel_plan(
        self,
        scope_kind: str,
        scope_id: int,
        category_id: str | None = None,
        *,
        job_id: str | None = None,
    ) -> ChannelPlan:
        self.plan_calls.append(category_id)
        if category_id is None:
            return self.plan.model_copy(update={"lobby_channel_id": None})
        return self.plan

    def post_job(self, job_id: str, update: JobUpdate) -> bool:
        self.jobs.append(update)
        return True


class MoveTaskTests(SimpleTestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.client_ = FakeClient(_plan())

    def run_move(
        self, direction: Literal["to_teams", "to_lobby"] = "to_teams"
    ) -> dict[int, MoveOutcome]:
        outcomes = move_tasks.run_move(
            "job",
            ("tournament", 5),
            direction,
            client=self.client_,
            api=self.api,
        )
        return {o.user_pk: o for o in outcomes}

    def test_moved(self) -> None:
        self.api.voice = {U1: LOBBY, U3: LOBBY}
        result = self.run_move()
        self.assertEqual(result[1].outcome, "moved")
        self.assertEqual(result[3].outcome, "moved")
        self.assertIn(("move_member", U1, TEAM_A), self.api.calls)
        self.assertIn(("move_member", U3, TEAM_B), self.api.calls)
        final = self.client_.jobs[-1]
        self.assertEqual(final.state, "done")
        self.assertTrue(final.release_scope)

    def test_already_in_target_counts_as_moved(self) -> None:
        self.api.voice = {U1: TEAM_A}
        self.assertEqual(self.run_move()[1].outcome, "moved")
        self.assertEqual(self.api.named("move_member"), [])

    def test_not_in_voice(self) -> None:
        self.assertEqual(self.run_move()[2].outcome, "not_in_voice")

    def test_not_in_guild(self) -> None:
        self.api.voice_errors[U2] = Err(DiscordWriteError.not_in_guild, 404, 10007)
        self.assertEqual(self.run_move()[2].outcome, "not_in_guild")

    def test_outside_category(self) -> None:
        self.api.voice = {U1: OUTSIDE}
        self.assertEqual(self.run_move()[1].outcome, "outside_category")
        self.assertEqual(self.api.named("move_member"), [])

    def test_no_discord(self) -> None:
        self.client_.plan.teams[0].members[1] = ChannelPlanMember(
            user_pk=2, discord_id=None
        )
        self.assertEqual(self.run_move()[2].outcome, "no_discord")
        self.assertNotIn(("get_voice_state", None), self.api.calls)

    def test_no_team_channel(self) -> None:
        self.client_.plan = _plan(records=[_record(11, TEAM_A, team_pk=1)])
        self.client_.plan.teams[1].record_id = None
        self.api.voice = {U3: LOBBY}
        self.assertEqual(self.run_move()[3].outcome, "no_team_channel")

    def test_no_lobby_when_lobby_vanished(self) -> None:
        self.api.channels = [c for c in self.api.channels if c["id"] != LOBBY]
        self.api.voice = {U1: TEAM_A}
        self.assertEqual(self.run_move("to_lobby")[1].outcome, "no_lobby")
        self.assertEqual(self.api.named("move_member"), [])

    def test_no_lobby_when_category_has_none(self) -> None:
        self.client_.plan = _plan(lobby=None)
        self.api.voice = {U1: TEAM_A}
        self.assertEqual(self.run_move("to_lobby")[1].outcome, "no_lobby")

    def test_bot_cannot_move_here_source_deny(self) -> None:
        self.api.channels[3]["permission_overwrites"] = _deny_bot(BIT[F.MOVE_MEMBERS])
        self.api.voice = {U1: LOBBY}
        outcome = self.run_move()[1]
        self.assertEqual(outcome.outcome, "bot_cannot_move_here")
        self.assertIn("Lobby", outcome.detail or "")
        self.assertIn("MOVE_MEMBERS", outcome.detail or "")

    def test_bot_cannot_move_here_target_deny(self) -> None:
        self.api.channels[1]["permission_overwrites"] = _deny_bot(BIT[F.CONNECT])
        self.api.voice = {U1: LOBBY}
        outcome = self.run_move()[1]
        self.assertEqual(outcome.outcome, "bot_cannot_move_here")
        self.assertIn("Team A", outcome.detail or "")
        self.assertEqual(self.api.named("move_member"), [])

    def test_bot_cannot_move_here_on_50013(self) -> None:
        self.api.voice = {U1: LOBBY}
        self.api.move_errors[U1] = Err(
            DiscordWriteError.missing_permissions, 403, 50013
        )
        self.assertEqual(self.run_move()[1].outcome, "bot_cannot_move_here")

    def test_failed(self) -> None:
        self.api.voice = {U1: LOBBY, U3: LOBBY}
        self.api.move_errors[U1] = Err(DiscordWriteError.http_error, 500)
        result = self.run_move()
        self.assertEqual(result[1].outcome, "failed")
        self.assertEqual(result[3].outcome, "moved")
        self.assertEqual(self.client_.jobs[-1].state, "partial")

    def test_bot_missing_fails_job(self) -> None:
        self.api.voice_errors[U1] = Err(DiscordWriteError.bot_missing, 404, 10004)
        move_tasks.run_move(
            "job", ("tournament", 5), "to_teams", client=self.client_, api=self.api
        )
        final = self.client_.jobs[-1]
        self.assertEqual(final.state, "failed")
        self.assertEqual(final.error, "bot_missing")
        self.assertTrue(final.release_scope)

    def test_to_lobby_clears_mute_and_reports_unmute_failed(self) -> None:
        self.api.voice = {U1: TEAM_A, U3: TEAM_B}
        self.api.mute_errors[U3] = Err(DiscordWriteError.http_error, 400)
        result = self.run_move("to_lobby")
        self.assertEqual(result[1].outcome, "moved")
        self.assertIsNone(result[1].detail)
        self.assertEqual(result[3].outcome, "moved")
        self.assertEqual(result[3].detail, "unmute_failed")
        moves = self.api.calls.index(("move_member", U1, LOBBY))
        self.assertLess(moves, self.api.calls.index(("clear_server_mute", U1)))
        self.assertEqual(self.client_.plan_calls, [None, CATEGORY])

    def test_to_teams_does_not_clear_mute(self) -> None:
        self.api.voice = {U1: LOBBY}
        self.run_move()
        self.assertEqual(self.api.named("clear_server_mute"), [])

    def test_only_scope_roster_members_targeted(self) -> None:
        self.api.voice = {U1: LOBBY, STRANGER: LOBBY}
        self.run_move()
        asked = {c[1] for c in self.api.named("get_voice_state")}
        self.assertEqual(asked, {U1, U2, U3})
        self.assertNotIn(STRANGER, {c[1] for c in self.api.named("move_member")})

    def test_plan_unavailable_fails_without_calls(self) -> None:
        self.client_.plan = ChannelPlan(available=False)
        move_tasks.run_move(
            "job", ("tournament", 5), "to_teams", client=self.client_, api=self.api
        )
        self.assertEqual(self.client_.jobs[-1].error, "plan_unavailable")
        self.assertEqual(self.api.calls, [])

    def test_unexpected_error_fails_job_and_releases_scope(self) -> None:
        self.api.voice = {U1: LOBBY}
        self.api.move_member = mock.Mock(side_effect=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            self.run_move()
        final = self.client_.jobs[-1]
        self.assertEqual((final.state, final.error), ("failed", "failed"))
        self.assertTrue(final.release_scope)

    def test_plan_fetch_error_fails_job(self) -> None:
        self.client_.fetch_channel_plan = mock.Mock(side_effect=OSError("down"))
        with self.assertRaises(OSError):
            self.run_move()
        final = self.client_.jobs[-1]
        self.assertEqual(final.state, "failed")
        self.assertTrue(final.release_scope)


class MoveBoundaryTests(MoveTaskTests):
    def test_new_private_destination_requires_approval(self) -> None:
        self.api.voice[U1] = LOBBY
        target = next(c for c in self.api.channels if c["id"] == TEAM_A)
        target["permission_overwrites"] = [
            {"id": GUILD, "type": 0, "allow": "0", "deny": str(BIT[F.VIEW_CHANNEL])}
        ]
        results = self.run_move()
        self.assertEqual(results[1].outcome, "outside_category")
        self.assertEqual(self.api.named("move_member"), [])

    def test_destination_is_reread_after_voice_state(self) -> None:
        self.api.voice[U1] = LOBBY
        original = self.api.get_voice_state

        def changed(g: str, u: str) -> Any:
            result = original(g, u)
            next(c for c in self.api.channels if c["id"] == TEAM_A)["parent_id"] = (
                OTHER_CATEGORY
            )
            return result

        self.api.get_voice_state = changed
        results = self.run_move()
        self.assertEqual(results[1].outcome, "outside_category")
        self.assertEqual(self.api.named("move_member"), [])

    def test_inflight_authority_or_lease_loss_blocks_member_write(self) -> None:
        self.api.voice[U1] = LOBBY
        original = self.api.get_voice_state

        def invalidate(g: str, u: str) -> Any:
            result = original(g, u)
            self.client_.fence_allowed = False
            return result

        self.api.get_voice_state = invalidate
        self.run_move()
        self.assertEqual(self.api.named("move_member"), [])
