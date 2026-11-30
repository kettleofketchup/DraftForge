from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from discordbot.dm import DMRequest, send_dm
from discordbot.models import DiscordDM, DiscordDMOutcome, DMKind, DMSubject
from discordbot.tests.ledger_bridge import ledger_bridge
from discordbot.tests.test_dm_send import _discord, _http_error, _raises
from league.models import League
from org.api_connections.orchestration import claim_work, step_dm_delivery
from org.models import OrgApiDmDelivery
from org.tests import test_api_connections_dm_delivery as fixtures
from org.tests.test_api_connections_push import FakeRemote, echo_ack
from tournament.models import Tournament


@override_settings(TEST=False, ORG_API_SCHEDULED_PULLS=False)
class DmIntegrationTests(TestCase):
    setUp = fixtures.DmDeliveryTests.setUp

    def send(self, key: str, *, failed: bool = False) -> int:
        league = League.objects.create(
            name="DM integration league", organization=self.org
        )
        tournament = Tournament.objects.create(
            name="DM integration tournament", league=league, date_played=self.now
        )
        req = DMRequest(
            kind=DMKind.TOURNAMENT_DRAFT_LINK,
            idempotency_key=key,
            discord_user_id=self.user.discordId,
            recipient_user_id=self.user.pk,
            organization_id=self.org.pk,
            subject=(DMSubject.TOURNAMENT, tournament.pk),
            context={"draft_id": 91},
            content="private draft invitation",
        )
        discord = _discord(
            post=_raises(_http_error(403, {"code": 50007})) if failed else None
        )
        with (
            ledger_bridge(),
            patch("discordbot.dm._rate_limited_request", side_effect=discord),
            self.captureOnCommitCallbacks() as callbacks,
        ):
            result = send_dm(req)
        self.assertEqual(callbacks, [])
        assert result.ledger_id is not None
        return result.ledger_id

    def drain(self, remote: FakeRemote) -> None:
        with patch("org.api_connections.dm_push.request_json", side_effect=remote):
            for claim in claim_work(now=timezone.now()):
                self.assertEqual(claim.kind, "dm_delivery")
                step_dm_delivery(claim.run_id, fence=claim.fence)

    def test_bot_send_reaches_adapter_once(self) -> None:
        ledger_id = self.send("integration-sent")
        self.assertEqual(DiscordDM.objects.get(pk=ledger_id).status, "sent")
        outcome = DiscordDMOutcome.objects.get(dm_id=ledger_id)
        self.assertEqual(
            (outcome.verified_organization_id, outcome.verified_recipient_id),
            (self.org.pk, self.user.pk),
        )
        self.assertEqual(outcome.snapshot["discord_user_id"], self.user.discordId)
        remote = FakeRemote([(200, echo_ack())])
        self.drain(remote)
        self.drain(remote)
        delivery = OrgApiDmDelivery.objects.get()
        self.assertEqual(delivery.state, "applied")
        self.assertEqual(len(remote.requests), 1)
        request = remote.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.idempotency_key, str(delivery.delivery_id))
        self.assertEqual(request.body, delivery.payload)
        self.assertEqual(
            set(request.body),
            {
                "schema_version",
                "type",
                "delivery_id",
                "organization_id",
                "recipient",
                "dm",
                "subject",
            },
        )
        payload = request.body["dm"]
        self.assertEqual(
            (payload["ledger_id"], payload["kind"], payload["status"]),
            (ledger_id, "tournament_draft_link", "sent"),
        )
        self.assertEqual(request.body["subject"]["draft_id"], 91)
        self.assertNotIn("private", str(request.body))

    def test_bot_failed_send_respects_include_unsent(self) -> None:
        ledger_id = self.send("integration-failed", failed=True)
        self.assertEqual(DiscordDM.objects.get(pk=ledger_id).status, "failed")
        remote = FakeRemote([(200, echo_ack())])
        self.drain(remote)
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        self.assertEqual(remote.requests, [])
        self.connection.dm_delivery_config = {"include_unsent": True}
        self.connection.save(update_fields=["dm_delivery_config"])
        self.send("integration-failed-included", failed=True)
        self.drain(remote)
        self.assertEqual(OrgApiDmDelivery.objects.get().state, "applied")
        self.assertEqual(len(remote.requests), 1)
        self.assertEqual(remote.requests[0].body["dm"]["status"], "failed")
