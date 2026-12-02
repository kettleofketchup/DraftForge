from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.tests import test_dsm_sync_task as sync


class AdoptedRevocationTests(sync.RevocationTaskTests):
    def test_zero_holders_does_not_hide_overwrite_failure(self) -> None:
        for code, expected in (
            (DiscordWriteError.missing_permissions, "blocked"),
            (DiscordWriteError.rate_limited, "pending"),
        ):
            with self.subTest(code=code):
                self.api.member_reads = [[sync._member(sync.BOT, sync.BOT_ROLE)]]
                self.api.errors["delete_role_overwrite"] = Err(code)
                result = self._run(self._plan(origin="adopted", delete_role=False))
                self.assertEqual(result.state, expected)
                self.assertEqual(result.holders_remaining, 0)
                self.assertIsNotNone(result.error)
