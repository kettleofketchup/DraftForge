from django.test import SimpleTestCase

import common.consumer_db as consumer_db_module
from draft.consumers import hero, team
from tournament import consumers as tournament_consumers


class WebSocketOwnershipTests(SimpleTestCase):
    def test_consumer_bindings_share_canonical_decorator(self) -> None:
        for module in (hero, team, tournament_consumers):
            with self.subTest(consumer=module.__name__):
                self.assertIs(module.consumer_db, consumer_db_module.consumer_db)
