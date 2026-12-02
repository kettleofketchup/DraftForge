import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import TestCase as DjangoTestCase
from django.test import override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot import membership_schemas as s
from discordbot import membership_worker as worker
from discordbot.internal_client.membership_sync import (
    MembershipSyncClient,
    MembershipTransportError,
)
from discordbot.membership_fetch import (
    Absent,
    AccessProof,
    MembershipFetchError,
    RosterSnapshot,
)
from discordbot.membership_fetch import roster_digest as worker_roster_digest
from discordbot.membership_tasks import dispatch_membership_sync
from org.discord_sync import config
from org.models import Organization, OrgDiscordMembershipRun, OrgUser

GUILD = "900000000000000001"
OTHER = "900000000000000002"
BOT = "900000000000000003"
USER = "900000000000000004"


def handle(phase: str = "claimed", guild: str = GUILD) -> s.RunHandle:
    now = datetime.now(UTC)
    return s.RunHandle(
        run_id=uuid4(),
        lease_token="lease",
        org_id=1,
        guild_id=guild,
        generation=1,
        source_epoch=uuid4(),
        source_revision=1,
        expires_at=now + timedelta(minutes=10),
        phase=phase,
        phase_cursor=0,
        lease_expires_at=now + timedelta(seconds=90),
    )


def check(index: int = 0, guild: str = GUILD) -> s.CheckHandle:
    now = datetime.now(UTC)
    return s.CheckHandle(
        token=f"check-{index}",
        discord_id=USER,
        guild_id=guild,
        claimed_at=now,
        baseline_revision=1,
        expires_at=now + timedelta(seconds=30),
    )


def client_for(runs: list[s.RunHandle]) -> Mock:
    client = Mock()
    client.targets.return_value = s.TargetsResponse(
        targets=[
            s.Target(org_id=i + 1, guild_id=guild, generation=1)
            for i, guild in enumerate(dict.fromkeys(r.guild_id for r in runs))
        ],
        next_cursor=None,
    )
    client.claim_due.side_effect = [
        s.ClaimRunsResponse(runs=runs),
        s.ClaimRunsResponse(runs=[]),
    ]
    client.finalize.return_value = s.FinalizeResponse(status="ready")
    client.stage_page.return_value = s.StagePageResponse(status="stored")
    client.advance.return_value = s.RunProgress(
        phase="checking", phase_cursor=0, complete=True
    )
    client.claim_checks.return_value = s.ClaimChecksResponse(checks=[])
    client.results.return_value = s.ApplyCounts(
        applied=1, unchanged=0, protected=0, stale=0, failed=0
    )
    return client


class LocalMembershipTransport:
    def __init__(self) -> None:
        self.api: APIClient = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN="membership-worker-test")

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self.api.get("/api/internal" + path, params or {})

    def post(self, path: str, data: dict[str, Any]) -> Any:
        return self.api.post("/api/internal" + path, data, format="json")


@override_settings(
    INTERNAL_SERVICE_TOKEN="membership-worker-test",
    INTERNAL_SERVICE_ALLOWED_IPS=["127.0.0.1"],
)
class MembershipWorkerIntegrationTest(DjangoTestCase):
    def setUp(self) -> None:
        self.owner: CustomUser = CustomUser.objects.create(username="worker-owner")
        self.member: CustomUser = CustomUser.objects.create(
            username="worker-departed", discordId=USER
        )
        self.org: Organization = Organization.objects.create(
            name="Worker integration", owner=self.owner, discord_server_id=GUILD
        )
        self.membership: OrgUser = OrgUser.objects.create(
            organization=self.org, user=self.member
        )
        config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )
        self.client: MembershipSyncClient = MembershipSyncClient(
            LocalMembershipTransport()
        )
        self.source: s.SourceClaimResponse = self.client.claim_source(
            s.SourceClaimRequest(guild_id=GUILD, producer_id="worker-test")
        )

    def test_repair_applies_absence_with_fresh_proof(self) -> None:
        with (
            patch.object(
                worker,
                "fetch_roster_strict",
                return_value=RosterSnapshot(BOT, 1, [], worker_roster_digest([]), 1),
            ),
            patch.object(
                worker,
                "verify_guild_access",
                side_effect=lambda *a, **kw: AccessProof(BOT, GUILD, datetime.now(UTC)),
            ),
            patch.object(worker, "fetch_member", return_value=Absent()),
        ):
            report = worker.dispatch(self.client, token="synthetic")
        self.membership.refresh_from_db()
        self.assertFalse(self.membership.is_active)
        self.assertEqual(report.finished, 1)
        self.assertEqual(OrgDiscordMembershipRun.objects.get().state, "completed")

    def test_released_run_resumes_and_rejects_old_lease(self) -> None:
        clock = [0.0]
        advance = self.client.advance

        def advance_then_stop(*args: Any, **kwargs: Any) -> s.RunProgress:
            result = advance(*args, **kwargs)
            clock[0] = 271.0
            return result

        claims: list[s.RunHandle] = []
        claim_due = self.client.claim_due

        def record_claim(body: s.ClaimRunsRequest) -> s.ClaimRunsResponse:
            result = claim_due(body)
            claims.extend(result.runs)
            return result

        with (
            patch.object(
                worker,
                "fetch_roster_strict",
                return_value=RosterSnapshot(BOT, 1, [], worker_roster_digest([]), 1),
            ) as fetch,
            patch.object(self.client, "advance", side_effect=advance_then_stop),
            patch.object(self.client, "claim_due", side_effect=record_claim),
        ):
            first = worker.dispatch(
                self.client, token="synthetic", clock=lambda: clock[0]
            )
        self.assertTrue(first.budget_exhausted)
        self.assertEqual(fetch.call_count, 1)
        old = claims[0]
        with self.assertRaises(MembershipTransportError):
            self.client.renew(
                old.run_id, s.RunLeaseRequest(lease_token=old.lease_token)
            )
        with (
            patch.object(worker, "fetch_roster_strict") as fetch,
            patch.object(
                worker,
                "verify_guild_access",
                side_effect=lambda *a, **kw: AccessProof(BOT, GUILD, datetime.now(UTC)),
            ),
            patch.object(worker, "fetch_member", return_value=Absent()),
        ):
            second = worker.dispatch(self.client, token="synthetic")
        self.assertEqual(second.finished, 1)
        fetch.assert_not_called()
        self.assertEqual(OrgDiscordMembershipRun.objects.get().pk, old.run_id)
        self.assertEqual(OrgDiscordMembershipRun.objects.get().state, "completed")

    def test_stale_run_does_not_starve_other_guilds(self) -> None:
        departed = CustomUser.objects.create(
            username="worker-other-departed", discordId="900000000000000006"
        )
        other_org = Organization.objects.create(
            name="Worker other", owner=self.owner, discord_server_id=OTHER
        )
        other_membership = OrgUser.objects.create(organization=other_org, user=departed)
        config.set_enabled(
            other_org, enabled=True, expected_generation=0, actor=self.owner
        )
        self.client.claim_source(
            s.SourceClaimRequest(guild_id=OTHER, producer_id="worker-test")
        )
        source = self.source
        stage_page = self.client.stage_page
        hinted: list[bool] = []

        def hint_then_stage(
            run_id: Any, body: s.StagePageRequest
        ) -> s.StagePageResponse:
            run = OrgDiscordMembershipRun.objects.get(pk=run_id)
            if run.guild_id == GUILD and not hinted:
                hinted.append(True)
                self.client.hint(
                    s.HintRequest(
                        guild_id=GUILD,
                        epoch=source.epoch,
                        owner_token=source.owner_token,
                        discord_id="900000000000000005",
                        kind="member_changed",
                        delivery_id=str(uuid4()),
                    )
                )
            return stage_page(run_id, body)

        present = [s.DiscordMemberPayload(discord_id=USER, username="kept", bot=False)]

        def roster(guild: str, **kwargs: Any) -> RosterSnapshot:
            members = present if guild == GUILD else []
            return RosterSnapshot(
                BOT, len(members) + 1, members, worker_roster_digest(members), 1
            )

        with (
            patch.object(
                worker,
                "fetch_roster_strict",
                side_effect=roster,
            ),
            patch.object(
                worker,
                "verify_guild_access",
                side_effect=lambda guild, **kw: AccessProof(
                    BOT, guild, datetime.now(UTC)
                ),
            ),
            patch.object(worker, "fetch_member", return_value=Absent()),
            patch.object(self.client, "stage_page", side_effect=hint_then_stage),
            patch.object(self.client, "fail") as fail,
        ):
            report = worker.dispatch(self.client, token="synthetic")
        self.assertTrue(hinted)
        fail.assert_not_called()
        self.assertEqual(report.failed, 0)
        self.assertEqual(report.finished, 1)
        guild_runs = OrgDiscordMembershipRun.objects.filter(organization=self.org)
        self.assertIn("stale", set(guild_runs.values_list("state", flat=True)))
        self.assertFalse(guild_runs.filter(state="failed").exists())
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(organization=other_org).state,
            "completed",
        )
        other_membership.refresh_from_db()
        self.assertFalse(other_membership.is_active)


class MembershipWorkerTest(TestCase):
    def setUp(self) -> None:
        self.fetch: Mock = patch.object(
            worker,
            "fetch_roster_strict",
            return_value=RosterSnapshot(BOT, 1, [], "a" * 64, 1),
        ).start()
        self.addCleanup(patch.stopall)

    def test_one_fetch_per_guild_fans_out(self) -> None:
        first = handle()
        runs = [first, handle().model_copy(update={"source_epoch": first.source_epoch})]
        client = client_for(runs)
        report = worker.dispatch(client, token="bot")
        self.assertEqual(report.finished, 2)
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(
            [call.args[0] for call in client.finalize.call_args_list],
            [r.run_id for r in runs],
        )
        self.assertEqual(client.finalize.call_args.args[1].raw_count, 1)

    def test_fetch_error_fails_runs_with_code_no_results(self) -> None:
        self.fetch.side_effect = MembershipFetchError("missing_access")
        client = client_for([handle(), handle()])
        report = worker.dispatch(client, token="bot")
        self.assertEqual(report.failed, 2)
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(
            [c.args[1].error_code for c in client.fail.call_args_list],
            ["missing_access"] * 2,
        )
        client.results.assert_not_called()
        client.finalize.assert_not_called()

    def test_access_lost_before_batch_posts_nothing_absent(self) -> None:
        client = client_for([])
        checks = [check()]
        with (
            patch.object(
                worker,
                "verify_guild_access",
                side_effect=MembershipFetchError("missing_access"),
            ),
            patch.object(worker, "fetch_member") as fetch,
        ):
            worker.process_checks(client, checks, token="bot")
        fetch.assert_not_called()
        body = client.results.call_args.args[0]
        self.assertIsNone(body.access_proof)
        self.assertEqual(
            [(r.state, r.reason) for r in body.results],
            [("unavailable", "missing_access")],
        )

    def test_check_batches_25_concurrency_2(self) -> None:
        client = client_for([handle("checking")])
        client.claim_checks.side_effect = [
            s.ClaimChecksResponse(checks=[check(i) for i in range(25)]),
            s.ClaimChecksResponse(checks=[check(25)]),
            s.ClaimChecksResponse(checks=[]),
            s.ClaimChecksResponse(checks=[]),
        ]
        active = maximum = 0
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def fetch(guild: str, discord_id: str, *, token: str) -> Absent:
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            if maximum == 1:
                try:
                    barrier.wait(timeout=0.1)
                except threading.BrokenBarrierError:
                    pass
            with lock:
                active -= 1
            return Absent()

        with (
            patch.object(
                worker,
                "verify_guild_access",
                return_value=AccessProof(BOT, GUILD, datetime.now(UTC)),
            ),
            patch.object(worker, "fetch_member", side_effect=fetch),
        ):
            worker.dispatch(client, token="bot")
        self.assertEqual(maximum, 2)
        self.assertEqual(
            [len(c.args[0].results) for c in client.results.call_args_list], [25, 1]
        )
        self.assertTrue(
            all(c.args[0].limit == 25 for c in client.claim_checks.call_args_list)
        )
        self.assertEqual(client.results.call_args.args[0].access_proof.guild_id, GUILD)
        self.fetch.assert_not_called()

    def test_pending_batches_are_grouped_by_guild(self) -> None:
        client = client_for([])
        with (
            patch.object(
                worker,
                "verify_guild_access",
                side_effect=lambda guild, **kw: AccessProof(
                    BOT, guild, datetime.now(UTC)
                ),
            ),
            patch.object(worker, "fetch_member", return_value=Absent()),
        ):
            worker.process_checks(client, [check(1), check(2, OTHER)], token="bot")
        bodies = [c.args[0] for c in client.results.call_args_list]
        self.assertEqual([b.access_proof.guild_id for b in bodies], [GUILD, OTHER])
        self.assertEqual([len(b.results) for b in bodies], [1, 1])

    def test_stops_before_soft_limit(self) -> None:
        client = client_for([handle()])
        now = [0.0]
        client.claim_due.side_effect = lambda body: (
            now.__setitem__(0, 271.0) or s.ClaimRunsResponse(runs=[handle()])
        )
        report = worker.dispatch(client, token="bot", clock=lambda: now[0])
        self.assertTrue(report.budget_exhausted)
        self.assertEqual(client.release.call_count, 1)
        self.fetch.assert_not_called()

    def test_two_dispatchers_finish_same_run_across_budget(self) -> None:
        run = handle("ready")
        client = client_for([run])
        now = [0.0]

        def advance(*args: object) -> s.RunProgress:
            now[0] = 271.0
            return s.RunProgress(phase="applying", phase_cursor=100, complete=False)

        client.advance.side_effect = advance
        first = worker.dispatch(client, token="bot", clock=lambda: now[0])
        self.assertTrue(first.budget_exhausted)
        client.release.assert_called_once_with(
            run.run_id, s.RunLeaseRequest(lease_token="lease")
        )
        resumed = run.model_copy(
            update={
                "phase": "applying",
                "phase_cursor": 100,
                "lease_token": "replacement",
            }
        )
        client = client_for([resumed])
        second = worker.dispatch(client, token="bot")
        self.assertEqual(second.finished, 1)
        self.assertEqual(client.finish.call_args.args[1].lease_token, "replacement")
        self.fetch.assert_not_called()

    def test_claims_one_guild_just_in_time(self) -> None:
        first, second = handle(), handle(guild=OTHER)
        client = client_for([first, second])
        client.claim_due.side_effect = [
            s.ClaimRunsResponse(runs=[first]),
            s.ClaimRunsResponse(runs=[]),
            s.ClaimRunsResponse(runs=[second]),
            s.ClaimRunsResponse(runs=[]),
        ]
        worker.dispatch(client, token="bot")
        self.assertEqual(
            [c.args[0].guild_id for c in client.claim_due.call_args_list],
            [GUILD, GUILD, OTHER, OTHER],
        )
        self.assertLess(
            client.method_calls.index(
                next(c for c in client.method_calls if c[0] == "finish")
            ),
            client.method_calls.index(
                next(
                    c
                    for c in client.method_calls
                    if c[0] == "claim_due" and c.args[0].guild_id == OTHER
                )
            ),
        )

    def test_new_revision_never_reuses_pre_hint_roster(self) -> None:
        first = handle()
        second = handle().model_copy(
            update={"source_epoch": first.source_epoch, "source_revision": 2}
        )
        client = client_for([first])
        client.claim_due.side_effect = [
            s.ClaimRunsResponse(runs=[first]),
            s.ClaimRunsResponse(runs=[second]),
            s.ClaimRunsResponse(runs=[]),
        ]
        report = worker.dispatch(client, token="bot")
        self.assertEqual(report.finished, 1)
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(
            [c.args[0] for c in client.finalize.call_args_list], [first.run_id]
        )
        self.assertIn(second.run_id, [c.args[0] for c in client.release.call_args_list])

    def test_dispatch_claims_at_most_ten_runs(self) -> None:
        client = client_for([handle("checking") for _ in range(10)])
        report = worker.dispatch(client, token="bot")
        self.assertEqual(report.claimed, 10)
        self.assertEqual(client.claim_due.call_count, 1)

    def test_renews_owned_runs_during_roster_fetch(self) -> None:
        client = client_for([handle(), handle()])
        now = [0.0]
        future = Mock()

        def fetch_result(*, timeout: float) -> RosterSnapshot:
            if now[0] == 0:
                now[0] = 30.0
                raise TimeoutError
            return RosterSnapshot(BOT, 1, [], "a" * 64, 1)

        future.result.side_effect = fetch_result
        with patch.object(worker, "ThreadPoolExecutor") as pool:
            pool.return_value.submit.return_value = future
            worker.dispatch(client, token="bot", clock=lambda: now[0])
        self.assertEqual(client.renew.call_count, 2)
        first_renew = next(
            i for i, call in enumerate(client.method_calls) if call[0] == "renew"
        )
        first_finalize = next(
            i for i, call in enumerate(client.method_calls) if call[0] == "finalize"
        )
        self.assertLess(first_renew, first_finalize)

    def test_hint_absent_without_proof_not_applied(self) -> None:
        client = client_for([])
        with (
            patch.object(worker, "verify_guild_access", return_value=None),
            patch.object(worker, "fetch_member", return_value=Absent()),
        ):
            worker.process_checks(client, [check()], token="bot")
        body = client.results.call_args.args[0]
        self.assertIsNone(body.access_proof)
        self.assertEqual(body.results[0].state, "unavailable")

    def test_expired_batch_never_posts_absence(self) -> None:
        client = client_for([])
        now = [0.0]

        def fetch(*args: object, **kwargs: object) -> Absent:
            now[0] = 31.0
            return Absent()

        with (
            patch.object(
                worker,
                "verify_guild_access",
                return_value=AccessProof(BOT, GUILD, datetime.now(UTC)),
            ),
            patch.object(worker, "fetch_member", side_effect=fetch),
        ):
            worker.process_checks(client, [check()], token="bot", clock=lambda: now[0])
        client.results.assert_not_called()

    def test_multiple_guilds_share_one_thirty_second_batch_window(self) -> None:
        client = client_for([])
        now = [0.0]
        checks = [
            check(1),
            check(2, OTHER).model_copy(
                update={"expires_at": datetime.now(UTC) + timedelta(seconds=60)}
            ),
        ]

        def fetch(*args: object, **kwargs: object) -> Absent:
            now[0] = 31.0
            return Absent()

        with (
            patch.object(
                worker,
                "verify_guild_access",
                side_effect=lambda guild, **kw: AccessProof(
                    BOT, guild, datetime.now(UTC)
                ),
            ) as proof,
            patch.object(worker, "fetch_member", side_effect=fetch),
        ):
            worker.process_checks(client, checks, token="bot", clock=lambda: now[0])
        self.assertEqual(proof.call_count, 1)
        client.results.assert_not_called()

    def test_failed_run_checks_fail_run_instead_of_finish(self) -> None:
        client = client_for([handle("checking")])
        client.claim_checks.side_effect = [
            s.ClaimChecksResponse(checks=[check()]),
            s.ClaimChecksResponse(checks=[]),
            s.ClaimChecksResponse(checks=[]),
        ]
        client.results.return_value = s.ApplyCounts(
            applied=0, unchanged=0, protected=0, stale=0, failed=1
        )
        with patch.object(
            worker,
            "verify_guild_access",
            side_effect=MembershipFetchError("missing_access"),
        ):
            report = worker.dispatch(client, token="bot")
        self.assertEqual(report.failed, 1)
        self.assertEqual(client.fail.call_args.args[1].error_code, "missing_access")
        client.finish.assert_not_called()

    def test_unfinished_checks_release_instead_of_reporting_finished(self) -> None:
        client = client_for([handle("checking")])
        client.advance.return_value = s.RunProgress(
            phase="checking", phase_cursor=0, complete=False
        )
        report = worker.dispatch(client, token="bot")
        self.assertEqual(report.finished, 0)
        client.finish.assert_not_called()
        self.assertEqual(client.release.call_count, 1)

    def test_completed_runs_do_not_attempt_stale_release(self) -> None:
        client = client_for([handle("checking")])
        worker.dispatch(client, token="bot")
        client.release.assert_not_called()

    def test_exception_releases_every_owned_run(self) -> None:
        client = client_for([handle(), handle()])
        client.finalize.side_effect = RuntimeError("backend disconnected")
        with self.assertRaises(RuntimeError):
            worker.dispatch(client, token="bot")
        self.assertEqual(client.release.call_count, 2)

    def test_aborted_stage_drops_run_without_failing_and_continues(self) -> None:
        member = s.DiscordMemberPayload(discord_id=USER, username="human", bot=False)
        self.fetch.return_value = RosterSnapshot(BOT, 2, [member], "a" * 64, 1)
        stale, other = handle(), handle(guild=OTHER)
        client = client_for([stale, other])
        client.claim_due.side_effect = [
            s.ClaimRunsResponse(runs=[stale]),
            s.ClaimRunsResponse(runs=[]),
            s.ClaimRunsResponse(runs=[other]),
            s.ClaimRunsResponse(runs=[]),
        ]
        client.stage_page.side_effect = [
            s.StagePageResponse(status="aborted"),
            s.StagePageResponse(status="stored"),
        ]
        report = worker.dispatch(client, token="bot")
        client.fail.assert_not_called()
        self.assertEqual(report.finished, 1)
        self.assertEqual(report.failed, 0)
        client.release.assert_not_called()

    def test_run_conflicts_drop_only_that_run(self) -> None:
        for method in ("finalize", "advance", "claim_checks", "finish"):
            with self.subTest(method=method):
                stale, other = handle(), handle(guild=OTHER)
                client = client_for([stale, other])
                client.claim_due.side_effect = [
                    s.ClaimRunsResponse(runs=[stale]),
                    s.ClaimRunsResponse(runs=[]),
                    s.ClaimRunsResponse(runs=[other]),
                    s.ClaimRunsResponse(runs=[]),
                ]
                original = getattr(client, method)
                fallback = original.return_value

                def reject(
                    run_or_body: Any, *args: Any, _fallback: Any = fallback
                ) -> Any:
                    run_id = getattr(run_or_body, "run_id", run_or_body)
                    if run_id == stale.run_id:
                        raise MembershipTransportError(409, "stale_lease")
                    return _fallback

                original.side_effect = reject
                report = worker.dispatch(client, token="bot")
                self.assertEqual(report.finished, 1)
                client.fail.assert_not_called()
                client.release.assert_not_called()

    def test_fail_conflict_does_not_abort_dispatch(self) -> None:
        self.fetch.side_effect = [
            MembershipFetchError("missing_access"),
            RosterSnapshot(BOT, 1, [], "a" * 64, 1),
        ]
        failing, other = handle(), handle(guild=OTHER)
        client = client_for([failing, other])
        client.claim_due.side_effect = [
            s.ClaimRunsResponse(runs=[failing]),
            s.ClaimRunsResponse(runs=[]),
            s.ClaimRunsResponse(runs=[other]),
            s.ClaimRunsResponse(runs=[]),
        ]
        client.fail.side_effect = MembershipTransportError(409, "stale_lease")
        report = worker.dispatch(client, token="bot")
        self.assertEqual(report.failed, 1)
        self.assertEqual(report.finished, 1)

    def test_renew_conflict_drops_run_and_continues(self) -> None:
        clock = [0.0]

        def slow_fetch(*args: Any, **kwargs: Any) -> RosterSnapshot:
            clock[0] += 60.0
            return RosterSnapshot(BOT, 1, [], "a" * 64, 1)

        self.fetch.side_effect = slow_fetch
        client = client_for([handle()])
        client.renew.side_effect = MembershipTransportError(409, "stale_lease")
        client.stage_page.return_value = s.StagePageResponse(status="aborted")
        report = worker.dispatch(client, token="bot", clock=lambda: clock[0])
        self.assertEqual(report.failed, 0)
        client.fail.assert_not_called()
        client.release.assert_not_called()
        client.claim_checks.assert_called()

    def test_target_transport_error_still_drains_pending_checks(self) -> None:
        client = client_for([handle()])
        client.claim_due.side_effect = MembershipTransportError(503, "unavailable")
        with self.assertRaises(MembershipTransportError):
            worker.dispatch(client, token="bot")
        self.assertEqual(
            [c.args[0].scope for c in client.claim_checks.call_args_list], ["pending"]
        )

    def test_unexpected_run_error_still_propagates(self) -> None:
        client = client_for([handle()])
        client.finalize.side_effect = MembershipTransportError(400, "invalid_request")
        with self.assertRaises(MembershipTransportError):
            worker.dispatch(client, token="bot")
        self.assertEqual(client.release.call_count, 1)

    def test_uploads_roster_in_pages_of_250(self) -> None:
        member = s.DiscordMemberPayload(discord_id=USER, username="human", bot=False)
        self.fetch.return_value = RosterSnapshot(BOT, 502, [member] * 501, "a" * 64, 1)
        client = client_for([handle()])
        worker.dispatch(client, token="bot")
        self.assertEqual(
            [len(c.args[1].members) for c in client.stage_page.call_args_list],
            [250, 250, 1],
        )
        self.assertEqual(
            [c.args[1].page_index for c in client.stage_page.call_args_list], [0, 1, 2]
        )
        self.assertEqual(client.finalize.call_args.args[1].page_count, 3)

    def test_noop_in_test_mode(self) -> None:
        with (
            override_settings(TEST=True),
            patch("discordbot.membership_tasks.dispatch") as dispatch,
        ):
            dispatch_membership_sync.run()
        dispatch.assert_not_called()
