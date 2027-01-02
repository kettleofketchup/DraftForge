from typing import Any
from unittest.mock import patch

from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League
from notifications.models import NotificationPreference, group_scope
from notifications.policy import set_preference, update_policy
from notifications.registry import (
    MESSAGE_TYPES,
    Channel,
    GroupKey,
    MessageKey,
    get_message_type,
)
from seasons.api_schemas import MyNotificationsOut
from seasons.models import LeagueSeasonSettings, Season
from seasons.notices.catalog import CATALOG
from seasons.tests.fixtures import make_season
from seasons.tests.test_permissions_matrix import MatrixCase, my_notifications_url

UPDATES = GroupKey.SEASON_UPDATES.value
SCOPE = group_scope(UPDATES)
PROPOSED = MessageKey.SEASON_RESCHEDULE_PROPOSED
DECLINED = MessageKey.SEASON_RESCHEDULE_DECLINED
FIXED_KEYS: tuple[MessageKey, ...] = (
    MessageKey.SEASON_TEAM_APPROVED,
    MessageKey.SEASON_TEAM_REJECTED,
    MessageKey.SEASON_RESULT_REVIEW,
    PROPOSED,
)
ACTION_LABELS = [
    "Team approved",
    "Team rejected",
    "Result reported",
    "New time proposed",
]
DM_LABELS = [
    message.label
    for message in (get_message_type(spec.key) for spec in CATALOG)
    if Channel.DM in message.channels
]


class MyNotificationsTest(MatrixCase):
    def setUp(self) -> None:
        self.season = make_season(self.league, status="regular_season")

    def use_fixed_types_only(self) -> None:
        self.patched(
            "seasons.services.notifications.CATALOG",
            tuple(spec for spec in CATALOG if spec.key in FIXED_KEYS),
        )

    def patched(self, target: str, value: object) -> None:
        patcher = patch(target, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def user(self, role: str = "member") -> CustomUser:
        user = self.roles[role]
        assert user is not None
        return user

    def call(
        self, method: str = "get", body: object = None, role: str = "member"
    ) -> Any:
        client: APIClient = self.client_for(role)
        return getattr(client, method)(
            my_notifications_url(self.season), body, format="json"
        )

    def read(self) -> dict[str, Any]:
        response = self.call()
        self.assertEqual(response.status_code, 200, response.content)
        MyNotificationsOut.model_validate(response.json())
        return response.json()

    def mute(self, muted: object, role: str = "member") -> Any:
        return self.call("put", {"updates_muted": muted}, role)

    def change_proposals(self, **update: object) -> None:
        types = tuple(
            m.model_copy(update=update) if m.key == PROPOSED else m
            for m in MESSAGE_TYPES
        )
        self.patched("notifications.policy.catalog.MESSAGE_TYPES", types)

    def test_anonymous_is_refused(self) -> None:
        for response in (self.call(role="anon"), self.mute(True, role="anon")):
            self.assertIn(response.status_code, {401, 403})
        self.assertFalse(NotificationPreference.objects.exists())

    def test_put_mutes_updates_for_the_caller_only(self) -> None:
        self.assertFalse(self.read()["updates_muted"])
        response = self.mute(True)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["updates_muted"])
        self.assertEqual(
            list(
                NotificationPreference.objects.values_list(
                    "user_id", "organization_id", "scope", "opted_out"
                )
            ),
            [(self.user().pk, self.org.pk, SCOPE, True)],
        )
        self.assertTrue(self.read()["updates_muted"])
        self.assertFalse(self.call(role="captain").json()["updates_muted"])

        self.assertFalse(self.mute(False).json()["updates_muted"])
        self.assertFalse(NotificationPreference.objects.get().opted_out)

    def test_bad_bodies_are_refused(self) -> None:
        for body in (
            {},
            [],
            {"updates_muted": "yes"},
            {"updates_muted": True, "user_id": self.user("captain").pk},
        ):
            with self.subTest(body=body):
                response = self.call("put", body)
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(NotificationPreference.objects.exists())

    def test_the_organization_choice_beats_the_global_one(self) -> None:
        set_preference(self.user(), SCOPE, opted_out=True)
        self.assertTrue(self.read()["updates_muted"])
        self.assertFalse(self.mute(False).json()["updates_muted"])

    def test_nothing_can_be_muted_without_a_mutable_type(self) -> None:
        self.use_fixed_types_only()
        data = self.read()
        self.assertFalse(data["can_mute"])
        self.assertEqual(data["always_sent"], ACTION_LABELS)

    def test_channel_posts_are_not_listed_as_always_sent(self) -> None:
        self.change_proposals(
            group=GroupKey.SEASON_POSTS, channels=(Channel.CHANNEL_POST,)
        )
        self.assertEqual(self.read()["always_sent"], ACTION_LABELS[:3])

    def test_updates_can_be_muted_and_are_not_always_sent(self) -> None:
        data = self.read()
        self.assertTrue(data["can_mute"])
        self.assertEqual(data["always_sent"], ACTION_LABELS)

    def test_policy_can_forbid_muting_the_group(self) -> None:
        update_policy(self.org, actor=None, opt_out_groups=[])
        data = self.read()
        self.assertFalse(data["can_mute"])
        self.assertEqual(data["always_sent"], DM_LABELS)

    def test_policy_can_make_one_message_essential(self) -> None:
        update_policy(self.org, actor=None, essential_keys=[DECLINED.value])
        data = self.read()
        self.assertTrue(data["can_mute"])
        self.assertEqual(data["always_sent"], [*ACTION_LABELS, "New time declined"])

    def test_works_while_seasons_are_off(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assertFalse(self.read()["updates_muted"])
        self.assertTrue(self.mute(True).json()["updates_muted"])

    def test_404_without_an_organization(self) -> None:
        League.objects.filter(pk=self.league.pk).update(organization=None)
        for response in (self.call(), self.mute(True)):
            self.assertEqual(response.status_code, 404)
        self.assertFalse(NotificationPreference.objects.exists())

    def test_404_for_a_draft_the_caller_cannot_see(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        for response in (self.call(), self.mute(True)):
            self.assertEqual(response.status_code, 404)
        self.assertFalse(NotificationPreference.objects.exists())
