from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from discordbot.models import DiscordManagedChannel
from discordbot.schemas import WatchedChannelsResponse
from discordbot.server_management import channels_service
from discordbot.server_management.internal_schemas_channels import (
    OccupancyChannel,
    OccupancyReport,
)
from events.models import EventVoicePresence
from league.models import League
from org.models import Organization
from tournament.models import Team, Tournament

TOKEN = "test-token"
GUILD = "100000000000000091"
CATEGORY = "200000000000000091"
LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_dsm_occupancy",
    }
}

State = DiscordManagedChannel.State


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN, CACHES=LOCMEM)
class OccupancyTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN=TOKEN)
        org = Organization.objects.create(name="Occ Org", discord_server_id=GUILD)
        league = League.objects.create(
            organization=org, name="Occ League", steam_league_id=93091
        )
        tournament = Tournament.objects.create(
            name="Occ Cup", date_played=timezone.now(), league=league
        )
        self.records = {}
        for i, state in enumerate(
            (State.ACTIVE, State.PENDING_DELETE, State.DELETED, State.CREATING)
        ):
            channel_id = f"30000000000000009{i}" if state != State.CREATING else None
            self.records[state] = DiscordManagedChannel.objects.create(
                guild_id=GUILD,
                channel_id=channel_id,
                parent_id=CATEGORY,
                kind=DiscordManagedChannel.Kind.TEAM_VOICE,
                name=f"Team {i}",
                tournament=tournament,
                team=Team.objects.create(tournament=tournament, name=f"Team {i}"),
                state=state,
            )

    def test_watched_channels_include_df_ids_without_presence_rows(self) -> None:
        response = self.api.get(reverse("internal_discord_voice_watched_channels"))
        self.assertEqual(response.status_code, 200)
        body = WatchedChannelsResponse.model_validate(response.json())
        self.assertEqual(body.channels, [])
        self.assertEqual(
            sorted(c.channel_id for c in body.dsm_channels),
            [
                self.records[State.ACTIVE].channel_id,
                self.records[State.PENDING_DELETE].channel_id,
            ],
        )
        self.assertEqual({c.guild_id for c in body.dsm_channels}, {GUILD})
        self.assertEqual(EventVoicePresence.objects.count(), 0)

    def test_snapshot_stored_with_five_minute_ttl(self) -> None:
        active = self.records[State.ACTIVE].channel_id
        deleted = self.records[State.DELETED].channel_id
        assert active and deleted
        report = OccupancyReport(
            guild_id=GUILD,
            channels=[
                OccupancyChannel(channel_id=active, member_ids=["1"]),
                OccupancyChannel(channel_id=deleted, member_ids=[]),
            ],
        )
        with patch.object(
            channels_service.cache, "set", wraps=channels_service.cache.set
        ) as setter:
            stored = channels_service.store_occupancy(report, timezone.now())
        self.assertEqual(stored, 1)
        (((key, value, ttl), _),) = setter.call_args_list
        self.assertEqual(key, f"dsm_occupancy:{active}")
        self.assertEqual(value["member_ids"], ["1"])
        self.assertEqual(ttl, 300)
        self.assertEqual(EventVoicePresence.objects.count(), 0)

    def test_get_returns_null_for_unknown(self) -> None:
        result = channels_service.read_occupancy(["300000000000000099"])
        self.assertEqual(result, {"300000000000000099": None})

    def test_other_guild_report_ignored(self) -> None:
        active = self.records[State.ACTIVE].channel_id
        assert active
        report = OccupancyReport(
            guild_id="100000000000000099",
            channels=[OccupancyChannel(channel_id=active, member_ids=[])],
        )
        self.assertEqual(channels_service.store_occupancy(report, timezone.now()), 0)
        self.assertIsNone(channels_service.read_occupancy([active])[active])

    def test_unavailable_report_clears_recorded_occupancy(self) -> None:
        active = self.records[State.ACTIVE].channel_id
        assert active
        now = timezone.now()
        channels_service.store_occupancy(
            OccupancyReport(
                guild_id=GUILD, channels=[OccupancyChannel(channel_id=active)]
            ),
            now,
        )
        channels_service.store_occupancy(
            OccupancyReport(
                guild_id=GUILD,
                available=False,
                channels=[OccupancyChannel(channel_id=active)],
            ),
            now,
        )
        self.assertEqual(channels_service.read_occupancy([active]), {active: None})
