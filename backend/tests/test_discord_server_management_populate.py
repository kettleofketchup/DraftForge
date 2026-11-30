from typing import Any
from unittest.mock import patch

from celery import Celery
from celery.app.task import Task
from django.test import TestCase, override_settings
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import DiscordServerManagement
from events.models import EventTeam
from tests.data.discord_permissions import PERMISSION_GUILD_ID
from tests.data.discord_server_management import DSM_GUILD_ID, DSM_ORG, DSM_USERS
from tests.populate.discord_server_management import (
    populate_discord_server_management_data,
)

CALLS: list[tuple[Any, ...]] = []


def forbid(*args: Any, **kwargs: Any) -> None:
    CALLS.append(args)
    raise AssertionError("populate dispatched a task or network request")


@override_settings(TEST=True)
class DiscordServerManagementPopulateTest(TestCase):
    def test_populate_dispatches_no_tasks(self) -> None:
        CALLS.clear()
        with (
            patch.object(Task, "apply_async", forbid),
            patch.object(Celery, "send_task", forbid),
            patch("requests.request", forbid),
            patch("requests.get", forbid),
            patch("requests.post", forbid),
            self.captureOnCommitCallbacks(execute=True),
        ):
            populate_discord_server_management_data(force=True)
            populate_discord_server_management_data()
            populate_discord_server_management_data(force=True)
        self.assertEqual(CALLS, [])
        row = DiscordServerManagement.objects.select_related("organization").get(
            organization_id=DSM_ORG.pk
        )
        self.assertEqual(row.state, "enabled")
        self.assertTrue(row.is_verified_fresh(row.organization.discord_server_id))
        self.assertEqual(row.categories.count(), 1)
        self.assertNotEqual(DSM_GUILD_ID, PERMISSION_GUILD_ID)
        for data in DSM_USERS:
            user = CustomUser.objects.get(pk=data.pk)
            self.assertEqual(user.discordId, data.discord_id)
            self.assertTrue(
                UserSocialAuth.objects.filter(
                    user=user, provider="discord", uid=data.discord_id
                ).exists()
            )
        self.assertEqual(
            EventTeam.objects.filter(event__organization_id=DSM_ORG.pk).count(), 2
        )
