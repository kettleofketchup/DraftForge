import threading
from collections.abc import Callable
from typing import Any
from unittest import skipUnless

from django.db import connection, connections
from django.test import TransactionTestCase

from app.models import CustomUser
from org.discord_sync.fence import FenceBusy, membership_fence
from org.discord_sync.lifecycle import (
    deactivate_membership,
    ensure_active_for_protected,
)
from org.models import Organization, OrgDiscordMembershipSync, OrgLog, OrgUser


class DepartureVsGrantRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="fence_owner")
        self.user = CustomUser.objects.create(username="fence_member")
        self.org = Organization.objects.create(name="Fence org", owner=self.owner)
        self.member = OrgUser.objects.create(organization=self.org, user=self.user)
        OrgDiscordMembershipSync.objects.create(organization=self.org)

    def depart(self) -> str:
        return deactivate_membership(self.org, self.user, run_id=None, generation=1)

    def grant(self) -> str:
        self.org.admins.add(self.user)
        return ensure_active_for_protected(self.org, self.user)

    def transfer(self) -> str:
        org = Organization.objects.nocache().get(pk=self.org.pk)
        org.owner = self.user
        org.save(update_fields=["owner"])
        return ensure_active_for_protected(org, self.user)

    def race(self, first: Callable[[], Any], second: Callable[[], Any]) -> list[Any]:
        barrier = threading.Barrier(2, timeout=10)
        attempting = threading.Event()
        results: list[Any] = [None, None]
        errors: list[BaseException] = []

        def worker(index: int, operation: Callable[[], Any]) -> None:
            try:
                if index == 1:
                    barrier.wait()
                    attempting.set()
                with membership_fence(self.org.pk):
                    results[index] = operation()
                    if index == 0:
                        barrier.wait()
                        if not attempting.wait(10):
                            raise AssertionError("Waiter did not start")
            except BaseException as exc:
                errors.append(exc)
                barrier.abort()
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=worker, args=(i, fn), daemon=True)
            for i, fn in enumerate((first, second))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
            self.assertFalse(thread.is_alive(), "Fence worker did not finish")
        if errors:
            raise errors[0]
        return results

    def assert_active_admin(self) -> None:
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.assertTrue(self.org.admins.filter(pk=self.user.pk).exists())

    def test_grant_then_departure(self) -> None:
        self.assertEqual(self.race(self.grant, self.depart), ["unchanged", "protected"])
        self.assert_active_admin()

    def test_departure_then_grant(self) -> None:
        self.assertEqual(
            self.race(self.depart, self.grant), ["deactivated", "reactivated"]
        )
        self.assert_active_admin()

    def test_transfer_vs_departure(self) -> None:
        self.race(self.depart, self.transfer)
        self.member.refresh_from_db()
        self.org.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.assertEqual(self.org.owner_id, self.user.pk)

    def test_transfer_then_departure(self) -> None:
        self.assertEqual(
            self.race(self.transfer, self.depart), ["unchanged", "protected"]
        )
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_two_departure_applies(self) -> None:
        self.assertEqual(
            self.race(self.depart, self.depart), ["deactivated", "unchanged"]
        )
        self.assertEqual(
            OrgLog.objects.filter(action="discord_sync_deactivated").count(), 1
        )

    def test_fence_serializes_concurrent_writers(self) -> None:
        revisions: list[int] = []

        def read_revision() -> int:
            revision = OrgDiscordMembershipSync.objects.get(
                organization=self.org
            ).fence_revision
            revisions.append(revision)
            return revision

        self.assertEqual(self.race(read_revision, read_revision), [1, 2])
        self.assertEqual(revisions, [1, 2])
        self.assertEqual(
            OrgDiscordMembershipSync.objects.get(organization=self.org).fence_revision,
            2,
        )

    @skipUnless(connection.vendor == "sqlite", "SQLite lock exhaustion")
    def test_fence_busy_exhaustion(self) -> None:
        barrier = threading.Barrier(2, timeout=10)
        errors: list[BaseException] = []

        def waiter() -> None:
            try:
                with connection.cursor() as cursor:
                    cursor.execute("PRAGMA busy_timeout=50")
                barrier.wait()
                with membership_fence(self.org.pk):
                    OrgUser.objects.filter(pk=self.member.pk).update(is_active=False)
            except BaseException as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        with membership_fence(self.org.pk):
            thread = threading.Thread(target=waiter, daemon=True)
            thread.start()
            barrier.wait()
            thread.join(10)
            self.assertFalse(thread.is_alive(), "Fence retry budget was not bounded")
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], FenceBusy)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.assertEqual(
            OrgDiscordMembershipSync.objects.get(organization=self.org).fence_revision,
            1,
        )


@skipUnless(connection.vendor == "postgresql", "PostgreSQL race twins")
class PgDepartureVsGrantRaceTests(DepartureVsGrantRaceTests):
    pass
