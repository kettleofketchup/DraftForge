import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.membership_fetch import AccessProof
from discordbot.models import DiscordMembershipSource
from org.api_connections.identity import user_identity_mutation
from org.discord_sync import checks, config, sources
from org.discord_sync.fence import membership_fence
from org.discord_sync.gates import request_member_check
from org.discord_sync.lifecycle import ensure_active_for_protected
from org.models import Organization, OrgLog, OrgUser
from org.tests.test_discord_sync_runs import BOT, GUILD, MEMBER


class ApplyRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        enqueue = patch("org.discord_names.enqueue_org_name_sync")
        enqueue.start()
        self.addCleanup(enqueue.stop)
        self.owner = CustomUser.objects.create(username="race_owner")
        self.user = CustomUser.objects.create(username="race_member", discordId=MEMBER)
        self.org = Organization.objects.create(
            name="Race", owner=self.owner, discord_server_id=GUILD
        )
        self.member = OrgUser.objects.create(organization=self.org, user=self.user)
        config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )
        sources.claim(GUILD, producer_label="tests", current_owner_token=None)
        self.now = timezone.now()
        DiscordMembershipSource.objects.filter(guild_id=GUILD).update(
            available_until=self.now + timedelta(minutes=5),
            owner_lease_expires_at=self.now + timedelta(minutes=5),
        )
        request_member_check(self.org, self.user, origin="hint")
        self.handle = checks.claim(scope="pending", run_id=None, now=self.now)[0]

    def apply(self) -> checks.ApplyCounts:
        return checks.apply_results(
            [
                checks.CheckResult(
                    token=self.handle.token,
                    state="absent",
                    access_proof=AccessProof(BOT, GUILD, self.now),
                )
            ],
            now=self.now,
        )

    def grant(self) -> None:
        with membership_fence(self.org.pk):
            self.org.admins.add(self.user)
            ensure_active_for_protected(self.org, self.user)

    def patch(self, guild: str) -> None:
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.patch(
            f"/api/organizations/{self.org.pk}/",
            {"discord_server_id": guild},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def aba(self) -> None:
        self.patch(BOT)
        self.patch(GUILD)

    def unlink(self) -> None:
        with user_identity_mutation(self.user):
            CustomUser.objects.filter(pk=self.user.pk).update(discordId=None)

    def relink(self) -> None:
        with user_identity_mutation(self.user):
            CustomUser.objects.filter(pk=self.user.pk).update(discordId=BOT)

    def race(
        self,
        first: Callable[[], Any],
        second: Callable[[], Any],
        *,
        identity_first: bool = False,
    ) -> list[Any]:
        locked = threading.Event()
        attempting = threading.Event()
        outputs: list[Any] = [None, None]
        errors: list[BaseException] = []

        def worker(index: int, operation: Callable[[], Any]) -> None:
            try:
                if index == 0:
                    with transaction.atomic():
                        if identity_first:
                            OrgUser.objects.select_for_update().get(pk=self.member.pk)
                        else:
                            with membership_fence(self.org.pk):
                                outputs[index] = operation()
                                locked.set()
                                self.assertTrue(attempting.wait(10))
                            return
                        outputs[index] = operation()
                        locked.set()
                        self.assertTrue(attempting.wait(10))
                else:
                    self.assertTrue(locked.wait(10))
                    if identity_first and connection.vendor == "postgresql":

                        def before_lock(
                            execute: Callable[..., Any],
                            sql: str,
                            params: Any,
                            many: bool,
                            context: Any,
                        ) -> Any:
                            if '"org_orguser"' in sql and "FOR UPDATE" in sql:
                                attempting.set()
                            return execute(sql, params, many, context)

                        with connection.execute_wrapper(before_lock):
                            outputs[index] = operation()
                    else:
                        attempting.set()
                        outputs[index] = operation()
            except BaseException as exc:
                errors.append(exc)
                locked.set()
                attempting.set()
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=worker, args=(i, fn), daemon=True)
            for i, fn in enumerate((first, second))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
            self.assertFalse(thread.is_alive(), "Apply race deadlocked")
        if errors:
            raise errors[0]
        return outputs

    def test_admin_grant_vs_absent_result(self) -> None:
        result = self.race(self.grant, self.apply)[1]
        self.assertEqual(result.protected, 1)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_install_switch_vs_apply(self) -> None:
        result = self.race(
            lambda: config.set_linked_guild(self.org, guild_id=BOT), self.apply
        )[1]
        self.assertEqual(result.stale, 1)

    def test_org_patch_switch_vs_apply(self) -> None:
        self.assertEqual(self.race(lambda: self.patch(BOT), self.apply)[1].stale, 1)

    def test_org_patch_aba_vs_apply(self) -> None:
        self.assertEqual(self.race(self.aba, self.apply)[1].stale, 1)

    def test_two_concurrent_applies_single_transition(self) -> None:
        results = self.race(self.apply, self.apply)
        self.assertEqual([r.applied for r in results], [1, 0])
        self.assertEqual(
            OrgLog.objects.filter(action="discord_sync_deactivated").count(), 1
        )

    def test_identity_unlink_vs_apply(self) -> None:
        self.assertEqual(
            self.race(self.unlink, self.apply, identity_first=True)[1].stale, 1
        )
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locking")
class PostgreSQLApplyRaceTests(ApplyRaceTests):
    def test_identity_relink_vs_apply(self) -> None:
        self.assertEqual(
            self.race(self.relink, self.apply, identity_first=True)[1].stale, 1
        )

    def test_apply_before_identity_unlink_no_deadlock(self) -> None:
        self.assertEqual(self.race(self.apply, self.unlink)[0].applied, 1)

    def test_apply_before_identity_relink_no_deadlock(self) -> None:
        self.assertEqual(self.race(self.apply, self.relink)[0].applied, 1)

    def test_apply_before_patch_aba(self) -> None:
        self.assertEqual(self.race(self.apply, self.aba)[0].applied, 1)

    def test_apply_before_grant(self) -> None:
        self.assertEqual(self.race(self.apply, self.grant)[0].applied, 1)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
