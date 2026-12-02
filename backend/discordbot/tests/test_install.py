from contextlib import AbstractContextManager
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.core import signing
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from discordbot.install_schemas import DiscordBotStatus, DiscordInstallLink
from discordbot.models import DiscordRoleRevocation, DiscordServerManagement
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.permissions.reader import snapshot_key, token_fingerprint
from discordbot.server_management.constants import SERVER_MANAGEMENT_BITS
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.services.install import STATE_SALT
from discordbot.services.users import bot_access_cache_key
from org.models import Organization, OrgLog

GUILD = "123456789012345678"
OTHER_GUILD = "876543210987654321"
APP = {
    "id": "999000111222333444",
    "install_params": {
        "scopes": ["bot", "applications.commands"],
        "permissions": "68672",
    },
}
CALLBACK = "/api/discord/install/callback/"
ACCESS_TOKEN = "exchange-access-token-value"
EXCHANGE = "discordbot.server_management.discord_api.exchange_install_code"


def _exchange(guild_id: str | None = GUILD) -> AbstractContextManager[MagicMock]:
    body: dict[str, Any] = {"access_token": ACCESS_TOKEN, "token_type": "Bearer"}
    if guild_id is not None:
        body["guild"] = {"id": guild_id, "name": "Synthetic Server"}
    return patch(EXCHANGE, return_value=Ok(body))


BOT = "223456789012345678"
BOT_INTEGRATION_ROLE = "323456789012345678"
BOT_EXTRA_ROLE = "423456789012345678"


def _role(
    role_id: str, permissions: int, *, managed: bool = False, position: int = 1
) -> dict[str, Any]:
    return {
        "id": role_id,
        "name": role_id,
        "permissions": str(permissions),
        "mentionable": False,
        "managed": managed,
        "position": position,
    }


def _bot_roles_fixture(integration_bits: int) -> dict[str, Any]:
    return {
        "/users/@me": {"id": BOT},
        f"/guilds/{GUILD}": {
            "id": GUILD,
            "owner_id": "523456789012345678",
            "roles": [
                _role(GUILD, 0, position=0),
                {
                    **_role(BOT_INTEGRATION_ROLE, integration_bits, managed=True),
                    "tags": {"bot_id": BOT},
                },
                {
                    **_role(
                        BOT_EXTRA_ROLE, BIT[F.KICK_MEMBERS], managed=True, position=2
                    ),
                    "tags": {"bot_id": "623456789012345678"},
                },
            ],
        },
        f"/guilds/{GUILD}/members/{BOT}": {
            "user": {"id": BOT},
            "roles": [BOT_INTEGRATION_ROLE, BOT_EXTRA_ROLE],
            "communication_disabled_until": None,
        },
    }


def _resp(status: int, body: Any = None) -> MagicMock:
    resp = MagicMock(status_code=status)
    resp.json.return_value = body
    return resp


def _discord(
    app_status: int = 200, guild_status: int = 200, app: dict[str, Any] = APP
) -> Any:
    def fake_get(url: str, **_: Any) -> MagicMock:
        if url.endswith("/applications/@me"):
            return _resp(app_status, app)
        if "/members" in url:
            return _resp(guild_status, [])
        return _resp(guild_status, {"id": GUILD, "name": "Kettle Server"})

    return patch("requests.get", side_effect=fake_get)


@override_settings(
    DISCORD_BOT_TOKEN="t",
    SOCIAL_AUTH_DISCORD_KEY=APP["id"],
    SOCIAL_AUTH_DISCORD_SECRET="login-secret",
    DISCORD_BOT_CLIENT_SECRET=None,
    SITE_URL="https://draftforge.test",
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "test_discord_install",
        }
    },
)
class DiscordInstallTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = CustomUser.objects.create_user(
            username="install_owner", password="x"
        )
        cls.admin = CustomUser.objects.create_user(
            username="install_admin", password="x"
        )
        cls.staff = CustomUser.objects.create_user(
            username="install_staff", password="x"
        )
        cls.org = Organization.objects.create(name="Install Org", owner=cls.owner)
        cls.org.admins.add(cls.admin)
        cls.org.staff.add(cls.staff)

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()

    def _link(self, user: CustomUser, tier: str | None = None) -> Any:
        self.client.force_authenticate(user)
        return self.client.get(
            f"/api/discord/organizations/{self.org.pk}/install-link/",
            {} if tier is None else {"tier": tier},
        )

    def _state(self, user: CustomUser, tier: str | None = None) -> str:
        state: dict[str, Any] = {"org": self.org.pk, "user": user.pk}
        if tier is not None:
            state["tier"] = tier
        return signing.dumps(state, salt=STATE_SALT)

    def _callback(self, user: CustomUser | None, **params: str) -> Any:
        if user is not None:
            self.client.force_login(user)
        return self.client.get(CALLBACK, params)

    def _query(self, response: Any) -> dict[str, list[str]]:
        location = urlparse(response["Location"])
        return {"path": [location.path], **parse_qs(location.query)}

    def test_link_for_admin_carries_install_params_and_state(self) -> None:
        with _discord():
            response = self._link(self.admin)

        self.assertEqual(response.status_code, 200)
        url = urlparse(DiscordInstallLink.model_validate(response.json()).url)
        query = parse_qs(url.query)
        self.assertEqual(query["client_id"], [APP["id"]])
        self.assertEqual(query["scope"], ["bot applications.commands"])
        self.assertEqual(query["permissions"], ["68672"])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(
            query["redirect_uri"],
            ["https://draftforge.test/api/discord/install/callback/"],
        )
        self.assertNotIn("guild_id", query)
        state = signing.loads(query["state"][0], salt=STATE_SALT)
        self.assertEqual(
            state, {"org": self.org.pk, "user": self.admin.pk, "tier": "base"}
        )

    def test_link_preselects_configured_server(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=GUILD)
        with _discord():
            response = self._link(self.owner)
        query = parse_qs(urlparse(response.json()["url"]).query)
        self.assertEqual(query["guild_id"], [GUILD])

    def test_link_forbidden_for_staff(self) -> None:
        with _discord():
            response = self._link(self.staff)
        self.assertEqual(response.status_code, 403)

    def test_link_unavailable_when_discord_fails(self) -> None:
        with _discord(app_status=500):
            response = self._link(self.admin)
        self.assertEqual(response.status_code, 503)
        self.assertIn("error", response.json())

    def test_callback_saves_server_and_clears_stale_access_cache(self) -> None:
        cache.set(bot_access_cache_key(GUILD), False)
        with _discord(), _exchange():
            response = self._callback(
                self.admin, state=self._state(self.admin), guild_id=GUILD, code="c"
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self._query(response),
            {
                "path": [f"/organizations/{self.org.pk}"],
                "settings": ["discord"],
                "discord": ["connected"],
            },
        )
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, GUILD)
        self.assertIsNone(cache.get(bot_access_cache_key(GUILD)))

    def _assert_error(self, response: Any, reason: str) -> None:
        self.assertEqual(response.status_code, 302)
        query = self._query(response)
        self.assertEqual(query["discord"], ["error"])
        self.assertEqual(query["reason"], [reason])
        self.org.refresh_from_db()
        self.assertIsNone(self.org.discord_server_id)

    def test_callback_cancelled(self) -> None:
        response = self._callback(
            self.admin, state=self._state(self.admin), error="access_denied"
        )
        self._assert_error(response, "cancelled")

    def test_callback_bad_state(self) -> None:
        response = self._callback(self.admin, state="tampered", guild_id=GUILD)
        self._assert_error(response, "expired")
        self.assertEqual(self._query(response)["path"], ["/organizations"])

    def test_callback_expired_state(self) -> None:
        state = self._state(self.admin)
        with patch("discordbot.services.install.STATE_MAX_AGE_S", -1):
            response = self._callback(self.admin, state=state, guild_id=GUILD)
        self._assert_error(response, "expired")

    def test_callback_rejects_different_user(self) -> None:
        response = self._callback(
            self.owner, state=self._state(self.admin), guild_id=GUILD
        )
        self._assert_error(response, "forbidden")

    def test_callback_rejects_signed_out(self) -> None:
        response = self._callback(None, state=self._state(self.admin), guild_id=GUILD)
        self._assert_error(response, "forbidden")

    def test_callback_rejects_demoted_admin(self) -> None:
        state = self._state(self.admin)
        self.org.admins.remove(self.admin)
        response = self._callback(self.admin, state=state, guild_id=GUILD)
        self._assert_error(response, "forbidden")

    def test_callback_rejects_malformed_guild(self) -> None:
        response = self._callback(
            self.admin, state=self._state(self.admin), guild_id="../../x"
        )
        self._assert_error(response, "invalid_server")

    def test_callback_rejects_guild_bot_cannot_see(self) -> None:
        with _discord(guild_status=403), _exchange(OTHER_GUILD):
            response = self._callback(
                self.admin,
                state=self._state(self.admin),
                guild_id=OTHER_GUILD,
                code="c",
            )
        self._assert_error(response, "bot_missing")

    def test_bot_status_denies_unrelated_user(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=GUILD)
        unrelated = CustomUser.objects.create_user(username="unrelated_status")
        self.client.force_authenticate(unrelated)
        with patch("discordbot.services.install.check_bot_guild_access") as access:
            response = self.client.get(
                f"/api/discord/organizations/{self.org.pk}/bot-status/"
            )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "Permission denied"})
        access.assert_not_called()

    def test_bot_status_allows_org_staff(self) -> None:
        self.client.force_authenticate(self.staff)
        response = self.client.get(
            f"/api/discord/organizations/{self.org.pk}/bot-status/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reason"], "no_server_configured")

    def test_status_without_server(self) -> None:
        self.client.force_authenticate(self.admin)
        response = self.client.get(
            f"/api/discord/organizations/{self.org.pk}/bot-status/"
        )
        status = DiscordBotStatus.model_validate(response.json())
        self.assertEqual(
            status,
            DiscordBotStatus(
                has_bot=False, reason="no_server_configured", guild_name=None
            ),
        )

    def test_status_includes_guild_name(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=GUILD)
        self.client.force_authenticate(self.admin)
        with _discord():
            response = self.client.get(
                f"/api/discord/organizations/{self.org.pk}/bot-status/"
            )
        self.assertEqual(
            response.json(),
            {"has_bot": True, "reason": None, "guild_name": "Kettle Server"},
        )

    def test_status_without_bot_omits_name(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=GUILD)
        self.client.force_authenticate(self.admin)
        with _discord(guild_status=403):
            response = self.client.get(
                f"/api/discord/organizations/{self.org.pk}/bot-status/"
            )
        self.assertEqual(
            response.json(), {"has_bot": False, "reason": None, "guild_name": None}
        )


@override_settings(
    DISCORD_BOT_TOKEN="t",
    SOCIAL_AUTH_DISCORD_KEY=APP["id"],
    SOCIAL_AUTH_DISCORD_SECRET="login-secret",
    DISCORD_BOT_CLIENT_SECRET=None,
    SITE_URL="https://draftforge.test",
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "test_discord_install_tiers",
        }
    },
)
class DiscordInstallTierTest(TestCase):
    owner: CustomUser
    admin: CustomUser
    site_admin: CustomUser
    org: Organization
    client: APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = CustomUser.objects.create_user(username="tier_owner", password="x")
        cls.admin = CustomUser.objects.create_user(username="tier_admin", password="x")
        cls.site_admin = CustomUser.objects.create_user(
            username="tier_site_admin", password="x", is_staff=True
        )
        cls.org = Organization.objects.create(name="Tier Org", owner=cls.owner)
        cls.org.admins.add(cls.admin)

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()

    def _link(self, user: CustomUser, tier: str | None = None) -> Any:
        self.client.force_authenticate(user)
        return self.client.get(
            f"/api/discord/organizations/{self.org.pk}/install-link/",
            {} if tier is None else {"tier": tier},
        )

    def _callback(
        self,
        user: CustomUser,
        tier: str | None = "server_management",
        **params: str,
    ) -> Any:
        state: dict[str, Any] = {"org": self.org.pk, "user": user.pk}
        if tier is not None:
            state["tier"] = tier
        self.client.force_login(user)
        return self.client.get(
            CALLBACK, {"state": signing.dumps(state, salt=STATE_SALT), **params}
        )

    def _query(self, response: Any) -> dict[str, list[str]]:
        self.assertEqual(response.status_code, 302)
        return parse_qs(urlparse(response["Location"]).query)

    def _bound_row(self, guild_id: str = GUILD) -> DiscordServerManagement:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=guild_id)
        return DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=guild_id,
            verified_at=timezone.now() - timedelta(days=3),
            verified_by=self.owner,
            admin_role_id="400000000000000001",
            admin_role_origin=DiscordServerManagement.Origin.CREATED,
        )

    def _logs(self, action: str) -> int:
        return (
            OrgLog.objects.nocache()
            .filter(organization=self.org, action=action)
            .count()
        )

    def test_management_callback_rechecks_roster_after_exchange(self) -> None:
        def demote(*args: object) -> Ok[dict[str, Any]]:
            self.org.admins.remove(self.admin)
            return Ok({"guild": {"id": GUILD}})

        with _discord(), patch(EXCHANGE, side_effect=demote):
            response = self._callback(self.admin, guild_id=GUILD, code="c")
        self.assertEqual(self._query(response)["reason"], ["forbidden"])
        self.assertFalse(
            DiscordServerManagement.objects.filter(organization=self.org).exists()
        )

    def test_management_callback_rechecks_server_after_exchange(self) -> None:
        def switch_server(*args: object) -> Ok[dict[str, Any]]:
            Organization.objects.filter(pk=self.org.pk).update(
                discord_server_id=OTHER_GUILD
            )
            return Ok({"guild": {"id": GUILD}})

        with _discord(), patch(EXCHANGE, side_effect=switch_server):
            response = self._callback(self.admin, guild_id=GUILD, code="c")
        self.assertEqual(self._query(response)["reason"], ["server_mismatch"])
        self.assertFalse(
            DiscordServerManagement.objects.filter(organization=self.org).exists()
        )

    def test_base_install_switch_dispatches_revocations_after_commit(self) -> None:
        self._bound_row()
        with (
            _discord(),
            _exchange(OTHER_GUILD),
            patch("discordbot.server_management.hooks.publish_task") as publish,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self._callback(self.admin, tier="base", guild_id=OTHER_GUILD, code="c")
        revocations = list(DiscordRoleRevocation.objects.values_list("pk", flat=True))
        self.assertEqual(len(revocations), 1)
        self.assertEqual(
            [call.args[1] for call in publish.call_args_list], [revocations]
        )

    def test_server_management_install_sets_verified_fields(self) -> None:
        with _discord(), _exchange():
            self._callback(self.admin, guild_id=GUILD, code="c")
        row = DiscordServerManagement.objects.get(organization=self.org)
        self.assertEqual(row.guild_id, GUILD)
        self.assertIsNotNone(row.verified_at)
        self.assertEqual(row.verified_by, self.admin)
        self.assertEqual(row.state, DiscordServerManagement.State.DISABLED)
        self.assertEqual(self._logs("discord_management_verified"), 1)
        self.assertEqual(self._logs("discord_management_guild_switch"), 0)

    def test_base_install_by_roster_admin_without_row_creates_none(self) -> None:
        with _discord(), _exchange():
            self._callback(self.admin, tier="base", guild_id=GUILD, code="c")
        self.assertFalse(
            DiscordServerManagement.objects.filter(organization=self.org).exists()
        )

    def test_base_install_by_non_roster_site_admin_same_guild_leaves_row_untouched(
        self,
    ) -> None:
        row = self._bound_row()
        with _discord(), _exchange():
            response = self._callback(
                self.site_admin, tier="base", guild_id=GUILD, code="c"
            )
        self.assertEqual(self._query(response)["discord"], ["connected"])
        fresh = DiscordServerManagement.objects.get(pk=row.pk)
        self.assertEqual(fresh.guild_id, GUILD)
        self.assertEqual(fresh.verified_at, row.verified_at)
        self.assertEqual(fresh.verified_by, self.owner)
        self.assertEqual(fresh.state, DiscordServerManagement.State.ENABLED)
        self.assertEqual(self._logs("discord_management_verified"), 0)

    def test_base_install_by_non_roster_site_admin_new_guild_switches_row(
        self,
    ) -> None:
        row = self._bound_row()
        with _discord(), _exchange(OTHER_GUILD):
            self._callback(self.site_admin, tier="base", guild_id=OTHER_GUILD, code="c")
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, OTHER_GUILD)
        fresh = DiscordServerManagement.objects.get(pk=row.pk)
        self.assertIsNone(fresh.guild_id)
        self.assertIsNone(fresh.verified_at)
        self.assertEqual(fresh.state, DiscordServerManagement.State.DISABLED)
        self.assertEqual(self._logs("discord_management_guild_switch"), 1)
        self.assertEqual(self._logs("discord_management_verified"), 0)

    def test_base_install_into_new_guild_while_enabled_runs_switch_once(self) -> None:
        row = self._bound_row()
        with _discord(), _exchange(OTHER_GUILD):
            self._callback(self.admin, tier="base", guild_id=OTHER_GUILD, code="c")
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, OTHER_GUILD)
        fresh = DiscordServerManagement.objects.get(pk=row.pk)
        self.assertEqual(fresh.guild_id, OTHER_GUILD)
        self.assertEqual(fresh.verified_by, self.admin)
        self.assertIsNotNone(fresh.verified_at)
        self.assertEqual(fresh.state, DiscordServerManagement.State.DISABLED)
        self.assertIsNone(fresh.admin_role_id)
        self.assertEqual(self._logs("discord_management_guild_switch"), 1)
        self.assertEqual(self._logs("discord_management_verified"), 1)

    def test_server_management_link_permissions(self) -> None:
        with _discord():
            response = self._link(self.admin, "server_management")
        self.assertEqual(response.status_code, 200)
        query = parse_qs(urlparse(response.json()["url"]).query)
        self.assertEqual(query["permissions"], [str(68672 | SERVER_MANAGEMENT_BITS)])
        self.assertEqual(query["permissions"], ["301010000"])
        state = signing.loads(query["state"][0], salt=STATE_SALT)
        self.assertEqual(state["tier"], "server_management")

    def test_portal_base_is_ored_in(self) -> None:
        app = {
            **APP,
            "install_params": {**APP["install_params"], "permissions": "16384"},
        }
        with _discord(app=app):
            base = self._link(self.admin)
            upgrade = self._link(self.admin, "server_management")
        base_bits = parse_qs(urlparse(base.json()["url"]).query)["permissions"]
        upgrade_bits = parse_qs(urlparse(upgrade.json()["url"]).query)["permissions"]
        self.assertEqual(base_bits, ["16384"])
        self.assertEqual(upgrade_bits, [str(16384 | SERVER_MANAGEMENT_BITS)])

    def test_bad_tier_400(self) -> None:
        with _discord():
            response = self._link(self.admin, "everything")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_tier")

    def test_non_roster_site_admin_server_management_link_403(self) -> None:
        with _discord():
            base = self._link(self.site_admin)
            upgrade = self._link(self.site_admin, "server_management")
        self.assertEqual(base.status_code, 200)
        self.assertEqual(upgrade.status_code, 403)
        self.assertEqual(upgrade.json()["code"], "not_permitted")

    def test_callback_redirect_carries_tier(self) -> None:
        with _discord(), _exchange():
            upgrade = self._callback(self.admin, guild_id=GUILD, code="c")
            base = self._callback(self.admin, tier=None, guild_id=GUILD, code="c")
        self.assertEqual(
            self._query(upgrade),
            {
                "settings": ["discord"],
                "discord": ["connected"],
                "tier": ["server_management"],
            },
        )
        self.assertEqual(
            self._query(base), {"settings": ["discord"], "discord": ["connected"]}
        )

    def test_callback_clears_guild_name_and_bumps_perm_generation(self) -> None:
        fp = token_fingerprint("t")
        generation = f"discord_perm_generation:{fp}:{GUILD}"
        cache.set(f"discord_bot_guild_name_{GUILD}", "Old Name")
        cache.set(generation, "old")
        cache.set(snapshot_key(fp, GUILD, "guild"), "stale")
        cache.set(snapshot_key(fp, GUILD, "member"), "stale")
        with _discord(), _exchange():
            self._callback(self.admin, guild_id=GUILD, code="c")
        self.assertIsNone(cache.get(f"discord_bot_guild_name_{GUILD}"))
        self.assertNotIn(cache.get(generation), (None, "old"))
        self.assertIsNone(cache.get(snapshot_key(fp, GUILD, "guild")))
        self.assertIsNone(cache.get(snapshot_key(fp, GUILD, "member")))

    def test_callback_binds_exchanged_guild(self) -> None:
        with _discord(), _exchange(OTHER_GUILD) as exchange:
            response = self._callback(self.admin, tier=None, code="the-code")
        self.assertEqual(self._query(response)["discord"], ["connected"])
        exchange.assert_called_once_with(
            "the-code",
            "https://draftforge.test/api/discord/install/callback/",
            APP["id"],
        )
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, OTHER_GUILD)

    def test_forged_guild_id_without_code_binds_nothing(self) -> None:
        with _discord(), patch(EXCHANGE) as exchange:
            response = self._callback(self.admin, guild_id=GUILD)
        self.assertEqual(self._query(response)["reason"], ["exchange_failed"])
        exchange.assert_not_called()
        self.org.refresh_from_db()
        self.assertIsNone(self.org.discord_server_id)

    def test_failed_exchange_binds_nothing(self) -> None:
        failed = Err(DiscordWriteError.http_error, http_status=400)
        for result in (failed, Ok({"access_token": ACCESS_TOKEN})):
            with self.subTest(result=result):
                with _discord(), patch(EXCHANGE, return_value=result):
                    response = self._callback(self.admin, guild_id=GUILD, code="c")
                self.assertEqual(self._query(response)["reason"], ["exchange_failed"])
                self.org.refresh_from_db()
                self.assertIsNone(self.org.discord_server_id)

    def test_query_guild_mismatch_refused(self) -> None:
        with _discord(), _exchange(OTHER_GUILD), capture_logs() as logs:
            response = self._callback(self.admin, guild_id=GUILD, code="c")
        self.assertEqual(self._query(response)["reason"], ["invalid_server"])
        self.assertIn("install_guild_mismatch", [e["event"] for e in logs])
        self.org.refresh_from_db()
        self.assertIsNone(self.org.discord_server_id)

    def test_server_management_callback_refuses_non_roster_site_admin(self) -> None:
        with _discord(), _exchange() as exchange:
            response = self._callback(self.site_admin, guild_id=GUILD, code="c")
        self.assertEqual(self._query(response)["reason"], ["forbidden"])
        exchange.assert_not_called()

    def test_access_token_not_logged(self) -> None:
        with _discord(), _exchange(), capture_logs() as logs:
            self._callback(self.admin, guild_id=GUILD, code="c")
        self.assertIn("install_connected", [e["event"] for e in logs])
        self.assertNotIn(ACCESS_TOKEN, repr(logs))

    @override_settings(SOCIAL_AUTH_DISCORD_KEY="200000000000000010")
    def test_link_refuses_mismatched_application_credentials(self) -> None:
        with _discord():
            result = self._link(self.admin)
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json()["code"], "install_configuration")
        self.assertIn("DISCORD_BOT_CLIENT_SECRET", result.json()["error"])
        self.assertNotIn("login-secret", result.content.decode())

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="200000000000000010",
        DISCORD_BOT_CLIENT_SECRET="bot-secret",
    )
    def test_link_accepts_dedicated_bot_credentials(self) -> None:
        with _discord():
            result = self._link(self.admin)
        self.assertEqual(result.status_code, 200)
        query = parse_qs(urlparse(result.json()["url"]).query)
        self.assertEqual(query["client_id"], [APP["id"]])
        self.assertNotIn("bot-secret", result.content.decode())

    def _configure(self, guild_id: str = GUILD) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=guild_id)

    def _link_query(self, tier: str | None = None) -> dict[str, list[str]]:
        with _discord():
            response = self._link(self.admin, tier)
        self.assertEqual(response.status_code, 200, response.content)
        return parse_qs(urlparse(response.json()["url"]).query)

    def test_management_link_locks_configured_server(self) -> None:
        self._configure()
        query = self._link_query("server_management")
        self.assertEqual(query["guild_id"], [GUILD])
        self.assertEqual(query["disable_guild_select"], ["true"])
        self.assertNotIn("disable_guild_select", self._link_query())

    def test_management_callback_refuses_another_server(self) -> None:
        self._configure()
        with _discord(), _exchange(OTHER_GUILD):
            response = self._callback(self.admin, guild_id=OTHER_GUILD, code="c")
        self.assertEqual(self._query(response)["reason"], ["server_mismatch"])
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, GUILD)

    def test_base_callback_can_still_switch_server(self) -> None:
        self._configure()
        with _discord(), _exchange(OTHER_GUILD):
            response = self._callback(
                self.admin, tier="base", guild_id=OTHER_GUILD, code="c"
            )
        self.assertEqual(self._query(response)["discord"], ["connected"])
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, OTHER_GUILD)

    @override_settings(TEST=True)
    def test_link_preserves_current_bot_integration_role_bits(self) -> None:
        self._configure()
        integration = BIT[F.MANAGE_EVENTS] | BIT[F.ADMINISTRATOR]
        cache.set(f"discord_perm_fixture:{GUILD}", _bot_roles_fixture(integration))
        for tier, requested in (
            (None, 68672),
            ("server_management", 68672 | SERVER_MANAGEMENT_BITS),
        ):
            with self.subTest(tier=tier):
                query = self._link_query(tier)
                self.assertEqual(
                    query["permissions"], [str(requested | BIT[F.MANAGE_EVENTS])]
                )

    @override_settings(TEST=True)
    def test_link_snapshot_failure_adds_no_bits(self) -> None:
        self._configure()
        fixture = _bot_roles_fixture(BIT[F.MANAGE_EVENTS])
        fixture[f"/guilds/{GUILD}"] = {"status": 500}
        cache.set(f"discord_perm_fixture:{GUILD}", fixture)
        self.assertEqual(self._link_query()["permissions"], ["68672"])

    def test_link_with_malformed_legacy_server_adds_no_bits(self) -> None:
        self._configure("legacy-server")
        query = self._link_query()
        self.assertEqual(query["permissions"], ["68672"])
