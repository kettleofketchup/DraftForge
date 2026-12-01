import unittest

from cacheops.conf import settings as cacheops_settings
from django.test import SimpleTestCase, TransactionTestCase

from tests.test_immutable_history_teardown import assert_protected, insert_state
from tournament.models import TeamState
from tournament.tests import test_team_management as management_tests
from tournament.tests import test_team_management_api as api_tests
from user.tests.test_cacheops_integration import _redis_reachable


class TeamRecorderTeardownSequenceTests(SimpleTestCase):
    databases = {"default"}

    def test_existing_transaction_bodies_then_guard_enforcement(self) -> None:
        self.assertTrue(cacheops_settings.CACHEOPS_ENABLED)
        self.assertTrue(_redis_reachable())

        class Enforcement(TransactionTestCase):
            def runTest(self) -> None:
                self.assertFalse(TeamState.objects.exists())
                insert_state(999)
                assert_protected(self)

        result = unittest.TestResult()
        unittest.TestSuite(
            [
                management_tests.TeamManagementCacheTests(
                    "test_rename_visible_through_team_view_cache"
                ),
                management_tests.HeroDraftCaptainCacheTests(
                    "test_herodraft_read_shows_new_captain"
                ),
                api_tests.CachedPermissionTests("test_permission_ignores_cached_team"),
                Enforcement(),
            ]
        ).run(result)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.failures, [])
        self.assertEqual(result.skipped, [])
        self.assertEqual(result.testsRun, 4)
