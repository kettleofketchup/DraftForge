from typing import Any

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from discordbot.models import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordServerManagement,
)
from discordbot.server_management import jobs
from discordbot.server_management.constants import org_lease_key, scope_job_key
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    DueCleanup,
    OccupancyResponse,
    RecordUpdateResponse,
)
from league.models import League
from org.models import Organization, OrgLog
from tournament.models import Team, Tournament

INTERNAL_TOKEN = "test-token"
LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test-dsm-internal-channels",
    }
}
GUILD = "100000000000000021"
CATEGORY = "200000000000000021"


@override_settings(INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN, CACHES=LOCMEM)
class InternalChannelViewTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN=INTERNAL_TOKEN)
        self.org = Organization.objects.create(
            name="Channel Org", discord_server_id=GUILD
        )
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=GUILD,
            verified_at=timezone.now(),
        )
        self.category = DiscordManagedCategory.objects.create(
            management=self.management,
            guild_id=GUILD,
            channel_id=CATEGORY,
            origin=DiscordManagedCategory.Origin.CREATED,
        )
        league = League.objects.create(
            organization=self.org, name="Channel League", steam_league_id=93021
        )
        self.tournament = Tournament.objects.create(
            name="Channel Cup", date_played=timezone.now(), league=league
        )
        self.team = Team.objects.create(tournament=self.tournament, name="Team 1")
        self.record = DiscordManagedChannel.objects.create(
            management=self.management,
            category=self.category,
            guild_id=GUILD,
            parent_id=CATEGORY,
            kind=DiscordManagedChannel.Kind.TEAM_VOICE,
            name="Team 1",
            tournament=self.tournament,
            team=self.team,
            state=DiscordManagedChannel.State.CREATING,
            claimed_at=timezone.now(),
        )

    def test_channel_lease_conflicts_with_role_sync_and_releases_only_owner(
        self,
    ) -> None:
        cache.set(org_lease_key(self.org.pk), "role-sync")
        url = f"/api/internal/discord/server-management/channels/tournament/{self.tournament.pk}/lease/"
        held = self.api.post(url, {}, format="json")
        self.assertEqual(held.status_code, 409)
        cache.delete(org_lease_key(self.org.pk))
        accepted = self.api.post(url, {}, format="json")
        self.assertEqual(accepted.status_code, 200)
        lease_id = accepted.json()["lease_id"]
        self.api.delete(f"{url}not-owner/")
        self.assertEqual(cache.get(org_lease_key(self.org.pk)), lease_id)
        self.api.delete(f"{url}{lease_id}/")
        self.assertIsNone(cache.get(org_lease_key(self.org.pk)))

    def test_queued_job_cannot_retarget_another_org(self) -> None:
        scope = ("tournament", self.tournament.pk)
        job_id = jobs.create_job("move_to_teams", self.org.pk, None, scope=scope)
        other = Organization.objects.create(
            name="New scope owner", discord_server_id="100000000000000022"
        )
        DiscordServerManagement.objects.create(
            organization=other,
            state="enabled",
            guild_id="100000000000000022",
            verified_at=timezone.now(),
        )
        league = self.tournament.league
        assert league is not None
        league.organization = other
        league.save(update_fields=["organization"])
        response = self.api.get(
            reverse("internal_dsm_channel_plan"),
            {"scope": "tournament", "id": self.tournament.pk, "job_id": job_id},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["available"])

    def test_channel_plan_route_shape(self) -> None:
        response = self.api.get(
            reverse("internal_dsm_channel_plan"),
            {"scope": "tournament", "id": self.tournament.pk, "category_id": CATEGORY},
        )
        self.assertEqual(response.status_code, 200)
        plan = ChannelPlan.model_validate(response.json())
        self.assertTrue(plan.available)
        self.assertEqual(plan.category_id, CATEGORY)
        self.assertEqual([r.id for r in plan.records], [self.record.pk])
        self.assertEqual(plan.teams[0].team_pk, self.team.pk)
        bad = self.api.get(
            reverse("internal_dsm_channel_plan"), {"scope": "x", "id": 1}
        )
        self.assertEqual(bad.status_code, 400)

    def test_channel_record_route_applies_updates(self) -> None:
        response = self.api.post(
            reverse("internal_dsm_channel_record"),
            {
                "updates": [
                    {
                        "id": self.record.pk,
                        "state": "active",
                        "channel_id": "300000000000000021",
                    },
                    {"id": 999999, "state": "deleted"},
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        body = RecordUpdateResponse.model_validate(response.json())
        self.assertEqual(body.applied, [self.record.pk])
        self.assertEqual(body.rejected, [999999])
        self.record.refresh_from_db()
        self.assertEqual(self.record.state, DiscordManagedChannel.State.ACTIVE)
        self.assertEqual(self.record.channel_id, "300000000000000021")
        invalid = self.api.post(
            reverse("internal_dsm_channel_record"),
            {"updates": [{"id": 1, "state": "bogus"}]},
            format="json",
        )
        self.assertEqual(invalid.status_code, 400)

    def test_due_cleanup_route_lists_due_records(self) -> None:
        DiscordManagedChannel.objects.filter(pk=self.record.pk).update(
            state=DiscordManagedChannel.State.PENDING_DELETE,
            channel_id="300000000000000022",
            delete_after=timezone.now(),
        )
        response = self.api.get(reverse("internal_dsm_due_cleanup"))
        self.assertEqual(response.status_code, 200)
        due = DueCleanup.model_validate(response.json())
        self.assertEqual([r.id for r in due.records], [self.record.pk])
        self.assertEqual(due.records[0].guild_id, GUILD)

    def test_occupancy_post_and_get(self) -> None:
        DiscordManagedChannel.objects.filter(pk=self.record.pk).update(
            state=DiscordManagedChannel.State.ACTIVE, channel_id="300000000000000023"
        )
        response = self.api.post(
            reverse("internal_dsm_occupancy"),
            {
                "guild_id": GUILD,
                "channels": [
                    {"channel_id": "300000000000000023", "member_ids": ["7", "8"]},
                    {"channel_id": "300000000000000024", "member_ids": []},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"stored": 1})
        read = self.api.get(
            reverse("internal_dsm_occupancy"),
            {"channel_ids": "300000000000000023,300000000000000024"},
        )
        self.assertEqual(read.status_code, 200)
        body = OccupancyResponse.model_validate(read.json())
        entry = body.channels["300000000000000023"]
        assert entry is not None
        self.assertEqual(entry.member_count, 2)
        self.assertIsNone(body.channels["300000000000000024"])
        self.assertEqual(
            self.api.get(
                reverse("internal_dsm_occupancy"), {"channel_ids": "1,x"}
            ).status_code,
            400,
        )


@override_settings(INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN, CACHES=LOCMEM)
class InternalJobViewTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN=INTERNAL_TOKEN)
        self.org = Organization.objects.create(name="Job Org")
        self.scope = ("tournament", 77)
        self.job_id = jobs.create_job("create", self.org.pk, None, scope=self.scope)
        self.assertTrue(jobs.acquire_scope_lock(self.scope, self.job_id))

    def post(self, body: dict[str, Any], job_id: str | None = None) -> Response:
        return self.api.post(
            reverse("internal_dsm_job", kwargs={"job_id": job_id or self.job_id}),
            body,
            format="json",
        )

    def test_job_update_route(self) -> None:
        response = self.post({"state": "running", "progress": 1, "total": 2})
        self.assertEqual(response.status_code, 204, response.content)
        entry = jobs.get_job(self.job_id)
        assert entry is not None
        self.assertEqual((entry["state"], entry["progress"]), ("running", 1))
        self.assertEqual(cache.get(scope_job_key(*self.scope)), self.job_id)
        self.assertFalse(OrgLog.objects.nocache().exists())
        report = [{"record_id": 1, "outcome": "created", "channel_id": "1"}]
        response = self.post({"state": "done", "report": report, "release_scope": True})
        self.assertEqual(response.status_code, 204)
        entry = jobs.get_job(self.job_id)
        assert entry is not None
        self.assertEqual((entry["state"], entry["report"]), ("done", report))
        self.assertIsNone(cache.get(scope_job_key(*self.scope)))
        log = OrgLog.objects.nocache().get(action="discord_team_channels_create")
        self.assertEqual(log.details["counts"], {"created": 1})

    def test_release_only_for_own_job(self) -> None:
        cache.set(scope_job_key(*self.scope), "someone-else")
        self.post({"state": "done", "release_scope": True})
        self.assertEqual(cache.get(scope_job_key(*self.scope)), "someone-else")

    def test_unknown_job_404_and_invalid_400(self) -> None:
        missing = self.post({"state": "done"}, "00000000-0000-4000-8000-000000000001")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.post({"state": "nope"}).status_code, 400)


@override_settings(INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN, CACHES=LOCMEM)
class ReviewEpochTests(InternalChannelViewTests):
    def test_job_cannot_follow_same_org_guild_switch_and_reverification(self) -> None:
        scope = ("tournament", self.tournament.pk)
        job_id = jobs.create_job("move_to_teams", self.org.pk, None, scope=scope)
        other_guild = "100000000000000022"
        Organization.objects.filter(pk=self.org.pk).update(
            discord_server_id=other_guild
        )
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            guild_id=other_guild, verified_at=timezone.now(), sync_generation=1
        )
        response = self.api.get(
            reverse("internal_dsm_channel_plan"),
            {"scope": "tournament", "id": self.tournament.pk, "job_id": job_id},
        )
        self.assertFalse(response.json()["available"])

    def test_job_cannot_follow_management_replacement(self) -> None:
        scope = ("tournament", self.tournament.pk)
        job_id = jobs.create_job("remove", self.org.pk, None, scope=scope)
        self.management.delete()
        DiscordServerManagement.objects.create(
            organization=self.org,
            guild_id=GUILD,
            state="enabled",
            verified_at=timezone.now(),
        )
        response = self.api.get(
            reverse("internal_dsm_channel_plan"),
            {"scope": "tournament", "id": self.tournament.pk, "job_id": job_id},
        )
        self.assertFalse(response.json()["available"])

    def test_write_fence_rejects_authority_and_lease_changes(self) -> None:
        self.api.post(
            f"/api/internal/discord/server-management/channels/tournament/{self.tournament.pk}/lease/",
            {},
            format="json",
        )
        lease_id = cache.get(org_lease_key(self.org.pk))
        body = {
            "epoch": {
                "org_id": self.org.pk,
                "management_id": self.management.pk,
                "guild_id": GUILD,
                "generation": 0,
            },
            "lease_id": lease_id,
            "category_ids": [CATEGORY],
        }
        url = "/api/internal/discord/server-management/channels/write-fence/"
        self.assertEqual(
            self.api.post(url, body, format="json").json(), {"allowed": True}
        )
        for fields in (
            {"state": "disabled"},
            {"sync_generation": 1},
            {"guild_id": "100000000000000022"},
        ):
            with self.subTest(fields=fields):
                DiscordServerManagement.objects.filter(pk=self.management.pk).update(
                    **fields
                )
                self.assertEqual(
                    self.api.post(url, body, format="json").json(), {"allowed": False}
                )
                DiscordServerManagement.objects.filter(pk=self.management.pk).update(
                    state="enabled", sync_generation=0, guild_id=GUILD
                )
        self.category.state = "removing"
        self.category.save(update_fields=["state"])
        self.assertEqual(
            self.api.post(url, body, format="json").json(), {"allowed": False}
        )
        self.category.state = "active"
        self.category.save(update_fields=["state"])
        cache.set(org_lease_key(self.org.pk), "new-worker")
        self.assertEqual(
            self.api.post(url, body, format="json").json(), {"allowed": False}
        )
