from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser

REFRESH_URL = "/api/avatars/refresh/"
RATE_LIMIT_KEY = "avatar_refresh_last_run"
RATE_LIMIT_MESSAGE = "Avatar refresh can only be run once per hour."
DELAY_TARGET = "user.tasks.avatar_refresh.refresh_avatars_batched.delay"
LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}


@override_settings(CACHES=LOCMEM_CACHE)
class RefreshAllAvatarsRateLimitTest(TestCase):
    def setUp(self) -> None:
        cache.delete(RATE_LIMIT_KEY)
        self.addCleanup(cache.delete, RATE_LIMIT_KEY)
        self.client = APIClient()

    def make_staff(self, username: str = "avatar_staff") -> CustomUser:
        return CustomUser.objects.create(username=username, is_staff=True)

    @patch(DELAY_TARGET)
    def test_staff_post_queues_refresh(self, delay: MagicMock) -> None:
        self.client.force_authenticate(user=self.make_staff())
        response = self.client.post(REFRESH_URL)

        self.assertEqual(response.status_code, 202)
        delay.assert_called_once_with()
        self.assertIsNotNone(cache.get(RATE_LIMIT_KEY))

    @patch(DELAY_TARGET)
    def test_anonymous_post_is_rejected(self, delay: MagicMock) -> None:
        response = self.client.post(REFRESH_URL)

        self.assertIn(response.status_code, (401, 403))
        delay.assert_not_called()
        self.assertIsNone(cache.get(RATE_LIMIT_KEY))

    @patch(DELAY_TARGET)
    def test_non_staff_post_is_rejected(self, delay: MagicMock) -> None:
        user = CustomUser.objects.create(username="avatar_plain_user")
        self.client.force_authenticate(user=user)
        response = self.client.post(REFRESH_URL)

        self.assertEqual(response.status_code, 403)
        delay.assert_not_called()
        self.assertIsNone(cache.get(RATE_LIMIT_KEY))

    @patch(DELAY_TARGET)
    def test_repeated_calls_queue_only_once(self, delay: MagicMock) -> None:
        self.client.force_authenticate(user=self.make_staff())
        responses = [self.client.post(REFRESH_URL) for _ in range(5)]

        self.assertEqual(responses[0].status_code, 202)
        for response in responses[1:]:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["message"], RATE_LIMIT_MESSAGE)
        delay.assert_called_once_with()

    @patch(DELAY_TARGET)
    def test_limit_is_shared_across_callers(self, delay: MagicMock) -> None:
        self.client.force_authenticate(user=self.make_staff("avatar_staff_a"))
        first = self.client.post(REFRESH_URL)

        self.client.force_authenticate(user=self.make_staff("avatar_staff_b"))
        second = self.client.post(REFRESH_URL)

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 200)
        delay.assert_called_once_with()

    @patch(DELAY_TARGET)
    def test_refresh_runs_again_after_limit_expires(self, delay: MagicMock) -> None:
        self.client.force_authenticate(user=self.make_staff())
        self.client.post(REFRESH_URL)
        cache.delete(RATE_LIMIT_KEY)

        response = self.client.post(REFRESH_URL)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(delay.call_count, 2)

    @patch(DELAY_TARGET)
    def test_get_is_not_allowed(self, delay: MagicMock) -> None:
        self.client.force_authenticate(user=self.make_staff())
        response = self.client.get(REFRESH_URL)

        self.assertEqual(response.status_code, 405)
        delay.assert_not_called()
