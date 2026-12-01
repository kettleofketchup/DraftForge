import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.test import SimpleTestCase


class DestinationConsentDocumentationTests(SimpleTestCase):
    def setUp(self) -> None:
        root = Path(__file__).resolve().parents[3]
        self.documents: dict[str, str] = {}
        for name in ("features", "deployment"):
            path = root / "docs" / name / "org-api-connections.md"
            self.assertTrue(path.is_file(), f"Required docs unavailable: {path}")
            self.documents[name] = path.read_text(encoding="utf-8")

    def _consent_section(self, name: str) -> str:
        text = self.documents[name]
        self.assertIn("\n## Destination consent", text)
        return text.split("\n## Destination consent", 1)[1]

    def test_receiver_pins_hello_to_out_of_band_address(self) -> None:
        text = self.documents["features"]
        self.assertIn("MUST send the hello only to", text)
        self.assertIn("configured out of band", text)
        self.assertIn("MUST treat every challenge field as untrusted input", text)
        self.assertIn("never to a host or URL derived from the challenge", text)
        self.assertIn("No callback URL", text)

    def test_unknown_connection_is_not_whole_origin_opt_out(self) -> None:
        text = self.documents["features"]
        self.assertIn("MUST return `404` for an unknown connection", text)
        self.assertIn("MUST NOT return `410` for an unknown connection", text)
        self.assertIn("`410 Gone` is only a whole-origin opt-out", text)

    def test_receiver_examples_cover_challenge_hello_and_withdraw(self) -> None:
        text = self._consent_section("features")
        messages = [
            json.loads(body)
            for body in re.findall(r"```json\n(.*?)\n```", text, re.DOTALL)
        ]
        by_type = {message.get("type"): message for message in messages}
        self.assertEqual(
            set(by_type),
            {
                "draftforge.consent_challenge",
                "draftforge.consent",
                "draftforge.consent_withdraw",
            },
        )
        challenge = by_type["draftforge.consent_challenge"]
        self.assertEqual(
            set(challenge),
            {
                "type",
                "version",
                "challenge",
                "connection_ref",
                "organization_id",
                "capabilities",
                "expires_at",
            },
        )
        for message in messages:
            self.assertEqual(message["version"], 1)
            self.assertEqual(message["capabilities"], ["mmr_push"])
            if "challenge" in message:
                self.assertEqual(message["challenge"], "<nonce-from-challenge>")
                self.assertEqual(message["connection_ref"], "<connection-reference>")
        self.assertIn("/.well-known/draftforge/consent", text)
        self.assertIn("/api/organizations/123/integration/v1/consent/", text)
        self.assertIn("Authorization: Bearer <connection-inbound-key>", text)
        self.assertIn("inline hello", text)

    def test_upgrade_requires_consent_or_restricted_attestation(self) -> None:
        text = self.documents["deployment"]
        for required in (
            "0044_destination_consent",
            "destination_consent_required",
            "creates no consent rows",
            "Direction flags stay on",
            "Unadopted deployment-managed promotion",
            "explicit exemption",
            "OrgApiPromotionAdoption",
            "PROMOTION_ADAPTOR",
            "BASE_URL",
            "attest_destination_consent",
            "--capability promotion_push",
            "30-day",
            "re-run",
            "only for the adopted connection",
        ):
            with self.subTest(required=required):
                self.assertIn(required, text)

    def test_operator_guide_covers_limits_and_residual_risks(self) -> None:
        text = self.documents["deployment"]
        for required in (
            "ORG_API_CONSENT_BLOCKED_ORIGINS",
            "org_api_origin_suppression",
            "registrable domain",
            "private suffixes",
            "network fetching disabled",
            "T13",
            "T20",
            "T21",
        ):
            with self.subTest(required=required):
                self.assertIn(required, text)

    def test_consent_examples_use_reserved_hosts_and_secret_placeholders(self) -> None:
        for name in self.documents:
            text = self._consent_section(name)
            for url in re.findall(r"https://[^\s`\"')]+", text):
                host = urlsplit(url).hostname
                self.assertIsNotNone(host)
                self.assertTrue(
                    host.endswith((".example", ".test", ".invalid"))
                    or host in {"example.com", "example.net", "example.org"},
                    f"Non-reserved consent example host in {name}: {host}",
                )
            self.assertNotRegex(text, r"dfc_[A-Za-z0-9_-]{43}")
            self.assertNotRegex(text, r"dfk_[A-Za-z0-9]+_[A-Za-z0-9_-]{16,}")
            self.assertNotRegex(text, r"dfconn_[0-9a-f]{16}")
