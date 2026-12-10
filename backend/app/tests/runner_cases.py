"""Test cases the runner tests execute themselves; not discovered as tests."""

from unittest import mock

from django.test import SimpleTestCase


class MockHoldingSubtestCase(SimpleTestCase):
    def setUp(self) -> None:
        self.clock = mock.MagicMock()

    def test_it(self) -> None:
        with self.subTest(kind="sync"):
            self.assertTrue(False)
