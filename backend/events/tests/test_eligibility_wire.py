from datetime import datetime, timezone

from django.test import SimpleTestCase
from pydantic import ValidationError

from events.eligibility_contract.reasons import (
    FixAction,
    FixKind,
    Reason,
    ReasonCode,
    Severity,
)
from events.eligibility_contract.schemas import EligibilityApi, ReasonPayload


class EligibilityWireTests(SimpleTestCase):
    def test_old_fix_normalizes_to_first_fix(self) -> None:
        payload = ReasonPayload.model_validate(
            {
                "code": "future_code",
                "severity": "needs_approval",
                "rule": "future-rule",
                "message": "Keep this message",
                "fix": {"kind": "future_action", "url": None},
                "params": {"value": 3},
            }
        )
        self.assertEqual(payload.fix, payload.fixes[0])
        self.assertEqual(payload.to_reason().as_dict(), payload.model_dump(mode="json"))

    def test_primary_matches_first_or_none(self) -> None:
        base = {
            "code": "profile_incomplete",
            "severity": "needs_approval",
            "rule": "r",
            "message": "m",
        }
        primary = {"kind": "update_profile", "url": "/profile"}
        for fixes in ([], [{"kind": "contact_host"}]):
            with self.subTest(fixes=fixes):
                value = ReasonPayload.model_validate(
                    {**base, "fix": primary, "fixes": fixes}
                )
                self.assertEqual(value.fix, value.fixes[0] if fixes else None)
        action = FixAction(FixKind.UPDATE_PROFILE)
        reason = Reason(
            ReasonCode.PROFILE_INCOMPLETE, Severity.NEEDS_APPROVAL, "r", "m", fix=action
        )
        self.assertEqual(reason.fixes, (action,))
        with self.assertRaises((AttributeError, TypeError)):
            reason.fixes += (action,)

    def test_metadata_round_trip_and_nulls(self) -> None:
        action = FixAction(
            FixKind.WAIT_UNTIL, available_at=datetime(2030, 1, 1, tzinfo=timezone.utc)
        )
        reason = Reason(
            ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS, Severity.BLOCK, "r", "m", fix=action
        )
        payload = ReasonPayload.from_reason(reason)
        data = payload.model_dump(mode="json")
        self.assertIsNone(data["fix"]["channel_id"])
        self.assertEqual(data["fix"]["available_at"], "2030-01-01T00:00:00Z")
        self.assertEqual(payload.to_reason(), reason)

    def test_invalid_severity_is_rejected_at_wire_boundary(self) -> None:
        with self.assertRaises(ValidationError):
            ReasonPayload.model_validate(
                {
                    "code": "future_code",
                    "severity": "unknown",
                    "rule": "r",
                    "message": "m",
                }
            )

    def test_generated_bundle(self) -> None:
        schema = EligibilityApi.model_json_schema(mode="serialization")
        self.assertTrue(
            {
                "FixActionPayload",
                "ReasonPayload",
                "SignupRefusalPayload",
                "EventPresentation",
            }
            <= schema["$defs"].keys()
        )
        self.assertEqual(
            schema["$defs"]["ReasonPayload"]["properties"]["code"]["type"], "string"
        )
