from typing import Any
from uuid import uuid4

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.membership_fetch import roster_digest
from discordbot.membership_schemas import DiscordMemberPayload
from org.discord_sync import config
from org.models import (
    Organization,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipSync,
    OrgUser,
)

GUILD = "900000000000000070"
BOT = "900000000000000071"
MEMBER = "900000000000000072"
DEPARTED = "900000000000000073"
BASE = "/api/internal/discord/membership-sync/"


@override_settings(
    INTERNAL_SERVICE_TOKEN="membership-test", INTERNAL_SERVICE_ALLOWED_IPS=["127.0.0.1"]
)
class MembershipAPITests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.client.credentials(HTTP_X_INTERNAL_TOKEN="membership-test")
        self.owner = CustomUser.objects.create(
            username="protocol-owner", is_superuser=True
        )
        self.org = Organization.objects.create(
            name="Protocol", owner=self.owner, discord_server_id=GUILD
        )
        config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )

    def post(self, route: str, body: dict[str, Any]) -> Any:
        return self.client.post(BASE + route + "/", body, format="json")

    def claim_source(self) -> dict[str, Any]:
        response = self.post(
            "sources/claim", {"guild_id": GUILD, "producer_id": "protocol-test"}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def claim_run(self) -> dict[str, Any]:
        response = self.post("runs/claim-due", {"guild_id": GUILD})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["runs"][0]

    def routes(self) -> list[str]:
        return [
            "targets",
            "sources/claim",
            "sources/heartbeat",
            "hints",
            "runs/claim-due",
            "checks/claim",
            "checks/results",
            "sweep",
        ] + [
            f"runs/{uuid4()}/{operation}"
            for operation in (
                "pages",
                "finalize",
                "advance",
                "renew",
                "release",
                "finish",
                "fail",
            )
        ]

    def test_requires_internal_token_and_ip(self) -> None:
        for route in self.routes():
            for token, ip in [
                ("", "127.0.0.1"),
                ("wrong", "127.0.0.1"),
                ("membership-test", "203.0.113.2"),
            ]:
                with self.subTest(route=route, token=token, ip=ip):
                    self.client.credentials(HTTP_X_INTERNAL_TOKEN=token)
                    method = self.client.get if route == "targets" else self.client.post
                    self.assertEqual(
                        method(
                            BASE + route + "/", {}, format="json", REMOTE_ADDR=ip
                        ).status_code,
                        403,
                    )

    def test_session_user_denied(self) -> None:
        self.client.credentials()
        self.client.force_login(self.owner)
        for route in self.routes():
            with self.subTest(route=route):
                method = self.client.get if route == "targets" else self.client.post
                self.assertEqual(
                    method(BASE + route + "/", {}, format="json").status_code, 403
                )

    def valid_body(self, route: str) -> dict[str, Any]:
        lease = {"lease_token": "lease"}
        source = {"guild_id": GUILD, "epoch": str(uuid4()), "owner_token": "owner"}
        bodies = {
            "sources/claim": {"guild_id": GUILD, "producer_id": "test"},
            "sources/heartbeat": {**source, "available": True},
            "hints": {
                **source,
                "discord_id": MEMBER,
                "kind": "member_changed",
                "delivery_id": "delivery",
            },
            "runs/claim-due": {},
            "checks/claim": {"scope": "pending"},
            "checks/results": {"results": []},
            "sweep": {},
            "pages": {**lease, "page_index": 0, "members": []},
            "finalize": {
                **lease,
                "page_count": 0,
                "raw_count": 1,
                "human_count": 0,
                "digest": "a" * 64,
                "bot_id": BOT,
            },
            "advance": lease,
            "renew": lease,
            "release": lease,
            "finish": lease,
            "fail": {**lease, "error_code": "fetch_failed"},
        }
        return bodies[
            route
            if not route.startswith("runs/") or route == "runs/claim-due"
            else route.rsplit("/", 1)[1]
        ]

    def test_extra_fields_rejected_422_or_400(self) -> None:
        for route in self.routes():
            with self.subTest(route=route):
                if route == "targets":
                    response = self.client.get(BASE + route + "/", {"unexpected": "x"})
                else:
                    response = self.post(
                        route, {**self.valid_body(route), "unexpected": True}
                    )
                self.assertIn(response.status_code, (400, 422))

    def test_body_over_limit_413(self) -> None:
        for route in self.routes():
            with self.subTest(route=route):
                response = self.client.generic(
                    "GET" if route == "targets" else "POST",
                    BASE + route + "/",
                    '{"x":"' + "a" * (512 * 1024) + '"}',
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 413)

    def test_page_over_250_rejected(self) -> None:
        member = {"discord_id": MEMBER, "username": "member", "bot": False}
        response = self.post(
            f"runs/{uuid4()}/pages",
            {"lease_token": "lease", "page_index": 0, "members": [member] * 251},
        )
        self.assertEqual(response.status_code, 400)

    def test_results_over_25_rejected(self) -> None:
        response = self.post(
            "checks/results", {"results": [{"token": "token", "state": "absent"}] * 26}
        )
        self.assertEqual(response.status_code, 400)

    def test_targets_only_enabled_and_paginated(self) -> None:
        Organization.objects.create(name="Disabled", owner=self.owner)
        for i in range(100):
            org = Organization.objects.create(
                name=f"Target {i}", owner=self.owner, discord_server_id=GUILD
            )
            OrgDiscordMembershipSync.objects.create(
                organization=org, enabled=True, guild_id=GUILD
            )
        response = self.client.get(BASE + "targets/")
        self.assertEqual(response.status_code, 200)
        first = response.json()
        self.assertEqual(len(first["targets"]), 100)
        second = self.client.get(
            BASE + "targets/", {"cursor": first["next_cursor"]}
        ).json()
        self.assertEqual(len(second["targets"]), 1)
        self.assertIsNone(second["next_cursor"])
        self.assertNotIn(
            second["targets"][0]["org_id"], [t["org_id"] for t in first["targets"]]
        )

    def test_end_to_end_protocol_happy_path(self) -> None:
        self.claim_source()
        user = CustomUser.objects.create(username="departed", discordId=DEPARTED)
        OrgUser.objects.create(organization=self.org, user=user)
        fresh_member = DiscordMemberPayload(
            discord_id="900000000000000074", username="fresh", nick="Fresh", bot=False
        )
        fresh_user = CustomUser.objects.create(
            username="fresh", discordId=fresh_member.discord_id
        )
        OrgUser.objects.create(organization=self.org, user=fresh_user)
        handle = self.claim_run()
        prefix = f"runs/{handle['run_id']}"
        lease = {"lease_token": handle["lease_token"]}
        members = [
            DiscordMemberPayload(discord_id=MEMBER, username="member", bot=False),
            DiscordMemberPayload(discord_id=BOT, username="bot", bot=True),
        ]
        for i, member in enumerate(members):
            response = self.post(
                prefix + "/pages",
                {**lease, "page_index": i, "members": [member.model_dump()]},
            )
            self.assertEqual(response.json(), {"status": "stored"})
        response = self.post(
            prefix + "/finalize",
            {
                **lease,
                "page_count": 2,
                "raw_count": 2,
                "human_count": 1,
                "digest": roster_digest(members[:1]),
                "bot_id": BOT,
            },
        )
        self.assertEqual(response.json(), {"status": "ready"})
        for _ in range(10):
            progress = self.post(prefix + "/advance", lease)
            self.assertEqual(progress.status_code, 200, progress.content)
            if progress.json()["phase"] == "checking":
                break
        else:
            self.fail("Run did not reach checking")
        claimed = self.post(
            "checks/claim", {"scope": "run", "run_id": handle["run_id"], **lease}
        )
        self.assertEqual(claimed.status_code, 200, claimed.content)
        results = [
            {
                "token": item["token"],
                "state": "present"
                if item["discord_id"] == fresh_member.discord_id
                else "absent",
                "member": fresh_member.model_dump()
                if item["discord_id"] == fresh_member.discord_id
                else None,
            }
            for item in claimed.json()["checks"]
        ]
        self.assertEqual({item["state"] for item in results}, {"absent", "present"})
        response = self.post(
            "checks/results", {"access_proof": self.proof(), "results": results}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertGreaterEqual(response.json()["applied"], 1)
        self.assertEqual(self.post(prefix + "/finish", lease).status_code, 200)
        run = OrgDiscordMembershipRun.objects.get(pk=handle["run_id"])
        self.assertEqual(run.state, "completed")
        self.assertEqual(run.summary["added"], 1)
        self.assertEqual(run.summary["deactivated"], 1)
        fresh_row = OrgUser.objects.get(organization=self.org, user=fresh_user)
        self.assertTrue(fresh_row.is_active)
        self.assertEqual(fresh_row.guild_nickname, "Fresh")
        self.assertFalse(
            OrgUser.objects.get(organization=self.org, user=user).is_active
        )

    def proof(self) -> dict[str, Any]:
        return {
            "bot_id": BOT,
            "guild_id": GUILD,
            "checked_at": timezone.now().isoformat(),
        }

    def hint_check(self, source: dict[str, Any]) -> dict[str, Any]:
        response = self.post(
            "hints",
            {
                "guild_id": GUILD,
                "epoch": source["epoch"],
                "owner_token": source["owner_token"],
                "discord_id": DEPARTED,
                "kind": "member_changed",
                "delivery_id": str(uuid4()),
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        response = self.post("checks/claim", {"scope": "pending"})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["checks"][0]

    def test_hint_absent_protocol(self) -> None:
        source = self.claim_source()
        user = CustomUser.objects.create(username="hinted", discordId=DEPARTED)
        row = OrgUser.objects.create(organization=self.org, user=user)
        check = self.hint_check(source)
        response = self.post(
            "checks/results",
            {"results": [{"token": check["token"], "state": "absent"}]},
        )
        self.assertEqual(response.json()["stale"], 1)
        row.refresh_from_db()
        self.assertTrue(row.is_active)
        check = self.hint_check(source)
        response = self.post(
            "checks/results",
            {
                "access_proof": self.proof(),
                "results": [{"token": check["token"], "state": "absent"}],
            },
        )
        self.assertEqual(response.json()["applied"], 1)
        row.refresh_from_db()
        self.assertFalse(row.is_active)

    def test_release_reclaim_protocol_same_run(self) -> None:
        source = self.claim_source()
        first = self.claim_run()
        prefix = f"runs/{first['run_id']}"
        self.assertEqual(
            self.post(prefix + "/renew", {"lease_token": "wrong"}).status_code, 409
        )
        self.assertEqual(
            self.post(
                prefix + "/renew", {"lease_token": first["lease_token"]}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                prefix + "/release", {"lease_token": first["lease_token"]}
            ).status_code,
            200,
        )
        second = self.claim_run()
        self.assertEqual(second["run_id"], first["run_id"])
        self.assertNotEqual(second["lease_token"], first["lease_token"])
        self.assertEqual(
            self.post(
                prefix + "/release", {"lease_token": first["lease_token"]}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.post(
                "sources/heartbeat",
                {
                    "guild_id": GUILD,
                    "epoch": source["epoch"],
                    "owner_token": source["owner_token"],
                    "available": True,
                },
            ).status_code,
            200,
        )

    def test_heartbeat_hints_dropped_is_strict_and_applied(self) -> None:
        source = self.claim_source()
        body = {
            "guild_id": GUILD,
            "epoch": source["epoch"],
            "owner_token": source["owner_token"],
            "available": True,
        }
        for value in ("yes", 1, None):
            with self.subTest(value=value):
                response = self.post(
                    "sources/heartbeat", {**body, "hints_dropped": value}
                )
                self.assertEqual(response.status_code, 400)
        response = self.post("sources/heartbeat", {**body, "hints_dropped": True})
        self.assertEqual(response.status_code, 200)
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        self.assertEqual((sync.state, sync.reason), ("degraded", "repair_incomplete"))

    def test_numeric_naive_proof_rejected(self) -> None:
        for checked_at in [
            1234567890,
            "2026-11-30T10:00:00",
            "2026-11-30T10:00:00+01:00",
        ]:
            with self.subTest(checked_at=checked_at):
                response = self.post(
                    "checks/results",
                    {
                        "access_proof": {**self.proof(), "checked_at": checked_at},
                        "results": [],
                    },
                )
                self.assertEqual(response.status_code, 400)

    def test_run_scope_requires_current_lease(self) -> None:
        self.claim_source()
        handle = self.claim_run()
        for extra, status in [({}, 400), ({"lease_token": "wrong"}, 409)]:
            response = self.post(
                "checks/claim", {"scope": "run", "run_id": handle["run_id"], **extra}
            )
            self.assertEqual(response.status_code, status)

    def test_source_conflict_and_guild_filter(self) -> None:
        self.claim_source()
        self.assertEqual(
            self.post(
                "sources/claim", {"guild_id": GUILD, "producer_id": "other"}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.post("runs/claim-due", {"guild_id": "900000000000000099"}).json(),
            {"runs": []},
        )
        self.assertEqual(self.post("sweep", {}).status_code, 200)
