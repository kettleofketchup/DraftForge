"""Cache-side state for the server-management E2E specs: fake guild and listings."""

from typing import Any

from django.core.cache import cache

from discordbot.permissions.reader import FIXTURE_TOKEN_FP, invalidate_guild_snapshots
from discordbot.server_management import jobs
from discordbot.server_management.constants import (
    org_lease_key,
    pending_key,
    scope_job_key,
)
from discordbot.server_management.fake import (
    arm_fake_guild,
    disarm_fake_guild,
    fake_writes,
)
from discordbot.services.channels import CHANNEL_KINDS
from tests.data.discord_server_management import (
    DSM_ADMIN,
    DSM_CATEGORY_ID,
    DSM_EVENT_PK,
    DSM_GUILD_ID,
    DSM_LEAGUE,
    DSM_LEAGUE_STAFF,
    DSM_MEMBER,
    DSM_ORG,
    DSM_OWNER,
    DSM_SITE_ADMIN,
    DSM_STAFF,
    DSM_TOURNAMENT,
    DSM_VOICE_IDS,
    dsm_permission_scenario,
    dsm_scenario,
)
from tests.populate.discord_server_management import (
    populate_discord_server_management_data,
)

FIXTURE_KEY = f"discord_perm_fixture:{DSM_GUILD_ID}"


def seed_listing_caches() -> None:
    scenario = cache.get(f"dsm_fake_guild:{DSM_GUILD_ID}")
    if not scenario:
        return
    cache.set(
        f"discord_roles_{DSM_GUILD_ID}",
        [
            r
            for r in scenario["roles"]
            if r["id"] != DSM_GUILD_ID and not r.get("managed")
        ],
        timeout=3600,
    )
    for kind, labels in CHANNEL_KINDS.items():
        key = (
            f"discord_channels_{DSM_GUILD_ID}"
            if kind == "text"
            else f"discord_channels_{kind}_{DSM_GUILD_ID}"
        )
        cache.set(
            key,
            [
                {**c, "type_label": labels[c["type"]]}
                for c in scenario["channels"]
                if c["type"] in labels
            ],
            timeout=3600,
        )


def set_dsm_scenario(name: str) -> None:
    scenario = dsm_scenario(name)
    disarm_fake_guild(DSM_GUILD_ID)
    arm_fake_guild(DSM_GUILD_ID, scenario)
    cache.set(FIXTURE_KEY, dsm_permission_scenario(scenario), timeout=None)
    invalidate_guild_snapshots(DSM_GUILD_ID)
    cache.delete(f"discord_perm_refresh:{FIXTURE_TOKEN_FP}:{DSM_GUILD_ID}")
    seed_listing_caches()


def _clear_sync() -> None:
    for scope in (("tournament", DSM_TOURNAMENT.pk), ("event", DSM_EVENT_PK)):
        key = scope_job_key(*scope)
        job_id = cache.get(key)
        if isinstance(job_id, str):
            cache.delete(jobs.job_key(job_id))
        cache.delete(key)
    cache.delete_many(
        [
            pending_key(DSM_ORG.pk),
            org_lease_key(DSM_ORG.pk),
            f"dsm_sync_throttle:{DSM_ORG.pk}",
        ]
    )


def reset_discord_server_management_data(enabled: bool = True) -> None:
    _clear_sync()
    populate_discord_server_management_data(force=True, enabled=enabled)
    set_dsm_scenario("all_granted")


def dsm_test_data() -> dict[str, Any]:
    return {
        "org_pk": DSM_ORG.pk,
        "league_pk": DSM_LEAGUE.pk,
        "tournament_pk": DSM_TOURNAMENT.pk,
        "event_pk": DSM_EVENT_PK,
        "category_id": DSM_CATEGORY_ID,
        "voice_ids": list(DSM_VOICE_IDS),
        "users": {
            "owner": DSM_OWNER.pk,
            "admin": DSM_ADMIN.pk,
            "staff": DSM_STAFF.pk,
            "member": DSM_MEMBER.pk,
            "league_staff": DSM_LEAGUE_STAFF.pk,
            "site_admin": DSM_SITE_ADMIN.pk,
        },
        "fake_writes": fake_writes(DSM_GUILD_ID),
    }
