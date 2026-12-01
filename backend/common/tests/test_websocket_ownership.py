import asyncio
import threading
from unittest.mock import patch

from django.test import SimpleTestCase

import common.consumer_db as consumer_db_module
from draft.consumers import hero, team
from tournament import consumers as tournament_consumers


class WebSocketOwnershipTests(SimpleTestCase):
    def test_consumer_bindings_share_canonical_decorator(self) -> None:
        for module in (hero, team, tournament_consumers):
            with self.subTest(consumer=module.__name__):
                self.assertIs(module.consumer_db, consumer_db_module.consumer_db)

    def test_independent_wrappers_share_live_executor(self) -> None:
        @consumer_db_module.consumer_db
        def first() -> tuple[str, str]:
            return "first result", threading.current_thread().name

        @consumer_db_module.consumer_db
        def second() -> tuple[str, str]:
            return "second result", threading.current_thread().name

        executor = consumer_db_module._consumer_db_executor
        self.assertIs(first._executor, executor)
        self.assertIs(second._executor, executor)
        self.assertIs(first._thread_sensitive, False)
        self.assertIs(second._thread_sensitive, False)
        self.assertEqual(executor._max_workers, 16)
        self.assertEqual(executor._thread_name_prefix, "ws-db")

        async def scenario() -> tuple[tuple[str, str], tuple[str, str]]:
            first_result = await first()
            second_result = await second()
            return first_result, second_result

        with patch("channels.db.close_old_connections"):
            first_result, second_result = asyncio.run(scenario())

        self.assertEqual(first_result[0], "first result")
        self.assertEqual(second_result[0], "second result")
        self.assertTrue(first_result[1].startswith("ws-db"), first_result[1])
        self.assertTrue(second_result[1].startswith("ws-db"), second_result[1])
        self.assertIs(executor._shutdown, False)
