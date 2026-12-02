"""Bounded membership repair over the internal HTTP protocol; no ORM access."""

import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event

from discordbot import membership_limits as limits
from discordbot import membership_schemas as s
from discordbot.internal_client.membership_sync import (
    MembershipSyncClient,
    MembershipTransportError,
)
from discordbot.membership_fetch import (
    Absent,
    MembershipFetchError,
    Present,
    RosterSnapshot,
    Unavailable,
    fetch_member,
    fetch_roster_strict,
    verify_guild_access,
)
from telemetry.logging import get_logger

log = get_logger(__name__)


@dataclass
class DispatchReport:
    claimed: int = 0
    finished: int = 0
    failed: int = 0
    checks: int = 0
    budget_exhausted: bool = False


@dataclass
class CheckBatchReport:
    posted: int = 0
    failure_reason: str | None = None


class BudgetExhausted(Exception):
    pass


class RunAborted(Exception):
    def __init__(self, code: str) -> None:
        self.code: str = code
        super().__init__(code)


RUN_REJECTED_STATUSES = frozenset({404, 409})


def run_rejected(exc: MembershipTransportError) -> bool:
    return exc.status in RUN_REJECTED_STATUSES


def process_checks(
    client: MembershipSyncClient,
    checks: list[s.CheckHandle],
    *,
    token: str,
    clock: Callable[[], float] = time.monotonic,
    deadline: float | None = None,
) -> CheckBatchReport:
    groups: dict[str, list[s.CheckHandle]] = defaultdict(list)
    for check in checks:
        groups[check.guild_id].append(check)
    report = CheckBatchReport()
    if not checks:
        return report
    remaining = min((c.expires_at - datetime.now(UTC)).total_seconds() for c in checks)
    end = min(
        clock() + min(remaining, limits.CHECK_RESULT_WINDOW_S),
        deadline if deadline is not None else float("inf"),
    )
    for guild_id, group in groups.items():
        if clock() >= end:
            continue
        proof: s.AccessProofPayload | None = None
        try:
            access = verify_guild_access(guild_id, token=token)
            if access is None or access.guild_id != guild_id:
                raise MembershipFetchError("missing_access")
            proof = s.AccessProofPayload.model_validate(access, from_attributes=True)
        except (MembershipFetchError, ValueError) as exc:
            reason = (
                exc.code if isinstance(exc, MembershipFetchError) else "fetch_failed"
            )
            results = [
                s.CheckResultPayload(token=c.token, state="unavailable", reason=reason)
                for c in group
            ]
        else:
            pool = ThreadPoolExecutor(max_workers=limits.CHECK_CONCURRENCY)

            def observe(check: s.CheckHandle) -> Present | Absent | Unavailable:
                if clock() >= end:
                    return Unavailable("fetch_failed")
                return fetch_member(guild_id, check.discord_id, token=token)

            futures = [pool.submit(observe, c) for c in group]
            results: list[s.CheckResultPayload] = []
            try:
                for check, future in zip(group, futures):
                    try:
                        observation = future.result(timeout=max(0, end - clock()))
                    except TimeoutError:
                        observation = Unavailable("fetch_failed")
                    if isinstance(observation, Present) and not observation.member.bot:
                        result = s.CheckResultPayload(
                            token=check.token,
                            state="present",
                            member=observation.member,
                        )
                    elif isinstance(observation, Absent):
                        result = s.CheckResultPayload(token=check.token, state="absent")
                    else:
                        result = s.CheckResultPayload(
                            token=check.token,
                            state="unavailable",
                            reason=observation.reason
                            if isinstance(observation, Unavailable)
                            else "fetch_failed",
                        )
                    results.append(result)
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
        if clock() < end:
            counts = client.results(
                s.CheckResultsRequest(access_proof=proof, results=results)
            )
            report.posted += len(results)
            if counts.failed:
                report.failure_reason = next(
                    (r.reason for r in results if r.reason), "fetch_failed"
                )
    return report


def dispatch(
    client: MembershipSyncClient,
    *,
    token: str,
    clock: Callable[[], float] = time.monotonic,
) -> DispatchReport:
    report = DispatchReport()
    deadline = clock() + limits.TASK_SOFT_LIMIT_S - limits.CHECK_RESULT_WINDOW_S
    owned: dict[str, s.RunHandle] = {}
    claimed: dict[str, s.RunHandle] = {}
    renewed_at = clock()

    def budget() -> None:
        if clock() >= deadline:
            raise BudgetExhausted

    def renew_owned(*, force: bool = False) -> None:
        nonlocal renewed_at
        budget()
        if not force and clock() - renewed_at < limits.HEARTBEAT_S:
            return
        for key, run in list(owned.items()):
            budget()
            try:
                client.renew(run.run_id, s.RunLeaseRequest(lease_token=run.lease_token))
            except MembershipTransportError as exc:
                if not run_rejected(exc):
                    raise
                owned.pop(key, None)
                if exc.code != "fence_busy":
                    claimed.pop(key, None)
                log.info(
                    "membership_run_dropped",
                    system="discord",
                    subsystem="members",
                    run_id=str(run.run_id),
                    guild_id=run.guild_id,
                    org_id=run.org_id,
                    reason=exc.code,
                )
        renewed_at = clock()

    def roster(guild_id: str) -> RosterSnapshot:
        stop = Event()

        def fetch_clock() -> float:
            if stop.is_set() or clock() >= deadline:
                raise BudgetExhausted
            return clock()

        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(
            fetch_roster_strict, guild_id, token=token, clock=fetch_clock
        )
        try:
            while True:
                budget()
                try:
                    return future.result(
                        timeout=min(limits.HEARTBEAT_S, max(0.01, deadline - clock()))
                    )
                except TimeoutError:
                    renew_owned(force=True)
        finally:
            stop.set()
            pool.shutdown(wait=False, cancel_futures=True)

    def drain(scope: str, run: s.RunHandle | None = None) -> None:
        while True:
            budget()
            renew_owned()
            body = s.ClaimChecksRequest(
                scope=scope,
                run_id=run.run_id if run else None,
                lease_token=run.lease_token if run else None,
            )
            batch = client.claim_checks(body).checks
            if not batch:
                return
            checked = process_checks(
                client, batch, token=token, clock=clock, deadline=deadline
            )
            report.checks += checked.posted
            if run is not None and checked.failure_reason:
                raise MembershipFetchError(checked.failure_reason)
            if checked.posted < len(batch):
                raise BudgetExhausted

    try:
        target_error: MembershipTransportError | None = None
        try:
            budget()
            client.sweep()
            cursor = 0
            seen: set[str] = set()
            while True:
                budget()
                targets = client.targets(cursor)
                for target in targets.targets:
                    if target.guild_id in seen:
                        continue
                    seen.add(target.guild_id)
                    snapshot: RosterSnapshot | None = None
                    snapshot_fence: tuple[str, int] | None = None
                    fetch_error: MembershipFetchError | None = None
                    while report.claimed < limits.DISPATCH_BATCH:
                        budget()
                        runs = client.claim_due(
                            s.ClaimRunsRequest(
                                guild_id=target.guild_id,
                                limit=limits.DISPATCH_BATCH - report.claimed,
                            )
                        ).runs
                        if not runs:
                            break
                        owned.update({str(r.run_id): r for r in runs})
                        claimed.update({str(r.run_id): r for r in runs})
                        report.claimed += len(runs)
                        budget()
                        for run in runs:
                            lease = s.RunLeaseRequest(lease_token=run.lease_token)
                            try:
                                if run.phase in {"claimed", "staging"}:
                                    if fetch_error is not None:
                                        raise fetch_error
                                    fence = (str(run.source_epoch), run.source_revision)
                                    if (
                                        snapshot_fence is not None
                                        and fence != snapshot_fence
                                    ):
                                        owned.pop(str(run.run_id), None)
                                        continue
                                    if snapshot is None:
                                        snapshot_fence = fence
                                        try:
                                            snapshot = roster(target.guild_id)
                                        except MembershipFetchError as exc:
                                            fetch_error = exc
                                            raise
                                    pages = [
                                        snapshot.members[
                                            i : i + limits.UPLOAD_PAGE_SIZE
                                        ]
                                        for i in range(
                                            0,
                                            len(snapshot.members),
                                            limits.UPLOAD_PAGE_SIZE,
                                        )
                                    ]
                                    for index, page in enumerate(pages):
                                        renew_owned()
                                        stored = client.stage_page(
                                            run.run_id,
                                            s.StagePageRequest(
                                                lease_token=run.lease_token,
                                                page_index=index,
                                                members=page,
                                            ),
                                        )
                                        if stored.status == "aborted":
                                            raise RunAborted("stage_aborted")
                                    renew_owned()
                                    result = client.finalize(
                                        run.run_id,
                                        s.FinalizeRequest(
                                            lease_token=run.lease_token,
                                            page_count=len(pages),
                                            raw_count=snapshot.raw_count,
                                            human_count=len(snapshot.members),
                                            digest=snapshot.digest,
                                            bot_id=snapshot.bot_id,
                                        ),
                                    )
                                    if result.status != "ready":
                                        owned.pop(str(run.run_id), None)
                                        continue
                                phase = (
                                    run.phase
                                    if run.phase not in {"claimed", "staging"}
                                    else "ready"
                                )
                                while phase in {"ready", "applying"}:
                                    renew_owned()
                                    phase = client.advance(run.run_id, lease).phase
                                if phase == "checking":
                                    drain("run", run)
                                    renew_owned()
                                    progress = client.advance(run.run_id, lease)
                                    if (
                                        progress.phase == "checking"
                                        and progress.complete
                                    ):
                                        client.finish(run.run_id, lease)
                                        claimed.pop(str(run.run_id), None)
                                        report.finished += 1
                                owned.pop(str(run.run_id), None)
                            except (RunAborted, MembershipTransportError) as exc:
                                if isinstance(
                                    exc, MembershipTransportError
                                ) and not run_rejected(exc):
                                    raise
                                owned.pop(str(run.run_id), None)
                                if exc.code != "fence_busy":
                                    claimed.pop(str(run.run_id), None)
                                log.info(
                                    "membership_run_dropped",
                                    system="discord",
                                    subsystem="members",
                                    guild_id=run.guild_id,
                                    org_id=run.org_id,
                                    run_id=str(run.run_id),
                                    generation=run.generation,
                                    reason=exc.code,
                                )
                            except MembershipFetchError as exc:
                                try:
                                    client.fail(
                                        run.run_id,
                                        s.FailRunRequest(
                                            lease_token=run.lease_token,
                                            error_code=exc.code,
                                        ),
                                    )
                                except MembershipTransportError as fail_exc:
                                    if not run_rejected(fail_exc):
                                        raise
                                report.failed += 1
                                owned.pop(str(run.run_id), None)
                                claimed.pop(str(run.run_id), None)
                                log.warning(
                                    "membership_repair_failed",
                                    system="discord",
                                    subsystem="members",
                                    guild_id=run.guild_id,
                                    org_id=run.org_id,
                                    run_id=str(run.run_id),
                                    generation=run.generation,
                                    reason=exc.code,
                                )
                if (
                    targets.next_cursor is None
                    or report.claimed >= limits.DISPATCH_BATCH
                ):
                    break
                cursor = targets.next_cursor
        except BudgetExhausted:
            report.budget_exhausted = True
        except MembershipTransportError as exc:
            target_error = exc
            log.warning(
                "membership_targets_failed",
                system="discord",
                subsystem="members",
                status=exc.status,
                reason=exc.code,
            )
        if not report.budget_exhausted:
            drain("pending")
        if target_error is not None:
            raise target_error
    except BudgetExhausted:
        report.budget_exhausted = True
    finally:
        for run in claimed.values():
            try:
                client.release(
                    run.run_id, s.RunLeaseRequest(lease_token=run.lease_token)
                )
            except MembershipTransportError:
                log.warning(
                    "membership_release_failed",
                    system="discord",
                    subsystem="members",
                    run_id=str(run.run_id),
                    guild_id=run.guild_id,
                )
        log.info(
            "membership_dispatch_finished",
            system="discord",
            subsystem="members",
            claimed=report.claimed,
            finished=report.finished,
            failed=report.failed,
            checks=report.checks,
            budget_exhausted=report.budget_exhausted,
        )
    return report
