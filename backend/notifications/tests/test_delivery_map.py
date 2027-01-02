from django.test import SimpleTestCase

from discordbot.models import DMKind, DMStatus
from notifications.delivery_map import (
    DM_KIND_BY_KEY,
    delivery_status_for,
    dm_kind_for,
)
from notifications.models import DeliveryStatus
from notifications.registry import Channel, MessageKey, get_message_type


class DMKindMapTests(SimpleTestCase):
    def test_issue_mapping(self) -> None:
        self.assertEqual(
            {k.value: v for k, v in DM_KIND_BY_KEY.items()},
            {
                "series.signup_reminder": DMKind.SIGNUP_REMINDER,
                "event.profile_reminder": DMKind.PROFILE_REMINDER,
                "tournament.draft_link": DMKind.TOURNAMENT_DRAFT_LINK,
                "tournament.herodraft_link": DMKind.TOURNAMENT_HERODRAFT_LINK,
                "lobby.info": DMKind.LOBBY_INFO,
                "rsvp.signup_receipt": DMKind.SIGNUP_CONFIRMATION,
                "rsvp.reachability_check": DMKind.SIGNUP_CONFIRMATION,
                "season.team_approved": DMKind.SEASON_NOTICE,
                "season.team_rejected": DMKind.SEASON_NOTICE,
                "season.result_review": DMKind.SEASON_NOTICE,
                "season.reschedule_proposed": DMKind.SEASON_NOTICE,
                "season.reschedule_declined": DMKind.SEASON_NOTICE,
                "season.match_time_changed": DMKind.SEASON_NOTICE,
                "season.roster_added": DMKind.SEASON_NOTICE,
                "season.roster_removed": DMKind.SEASON_NOTICE,
                "season.match_reminder": DMKind.SEASON_NOTICE,
            },
        )

    def test_mapped_keys_are_dm_types(self) -> None:
        for key in DM_KIND_BY_KEY:
            with self.subTest(key=key):
                self.assertIn(Channel.DM, get_message_type(key).channels)

    def test_unmapped_key_is_rejected(self) -> None:
        for key in (MessageKey.RSVP_PROMOTION, "nope.nope"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                dm_kind_for(key)


class DeliveryStatusMapTests(SimpleTestCase):
    def test_outcome_table(self) -> None:
        table: dict[str, DeliveryStatus | None] = {
            DMStatus.SENT: DeliveryStatus.SENT,
            DMStatus.FAILED: DeliveryStatus.FAILED,
            DMStatus.UNKNOWN: DeliveryStatus.UNKNOWN,
            DMStatus.SKIPPED_TEST_MODE: DeliveryStatus.SKIPPED_TEST,
            DMStatus.SKIPPED_NO_DISCORD: DeliveryStatus.SKIPPED_NO_DISCORD,
            DMStatus.SKIPPED_DISABLED: DeliveryStatus.FAILED,
            "ledger_unavailable": None,
        }
        for outcome, expected in table.items():
            with self.subTest(outcome=outcome):
                self.assertEqual(delivery_status_for(outcome), expected)

    def test_duplicate_mirrors_ledger_row_while_pending(self) -> None:
        table: dict[str, DeliveryStatus | None] = {
            DMStatus.SENT: DeliveryStatus.SENT,
            DMStatus.FAILED: DeliveryStatus.FAILED,
            DMStatus.UNKNOWN: DeliveryStatus.UNKNOWN,
            DMStatus.SKIPPED_TEST_MODE: DeliveryStatus.SKIPPED_TEST,
            DMStatus.PENDING: None,
        }
        for ledger, expected in table.items():
            with self.subTest(ledger=ledger):
                self.assertEqual(
                    delivery_status_for("duplicate", ledger_status=ledger), expected
                )
        self.assertIsNone(delivery_status_for("duplicate"))

    def test_refused_resend_of_failed_delivery_records_nothing(self) -> None:
        self.assertIsNone(
            delivery_status_for(
                "duplicate",
                ledger_status=DMStatus.FAILED,
                delivery_status=DeliveryStatus.FAILED,
            )
        )
