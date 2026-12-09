from django.test import SimpleTestCase

from events import serializers
from events.serializers import events, ready_check
from events.signups import serializers as signup_serializers


class SerializerImportTests(SimpleTestCase):
    def test_ready_check_exports_keep_public_imports(self) -> None:
        for name in (
            "EventStaffUserSerializer",
            "ReadyCheckEntrySerializer",
            "ReadyCheckSerializer",
            "ReadyCheckResolveInputSerializer",
            "ReadyCheckConfirmInputSerializer",
            "VoicePresenceOverrideInputSerializer",
        ):
            with self.subTest(name=name):
                self.assertIs(getattr(serializers, name), getattr(ready_check, name))

    def test_event_exports_keep_public_imports(self) -> None:
        for name in serializers.__all__:
            if hasattr(events, name):
                with self.subTest(name=name):
                    self.assertIs(getattr(serializers, name), getattr(events, name))
        self.assertIs(
            serializers.ONE_OFF_OVERRIDE_FIELDS, events.ONE_OFF_OVERRIDE_FIELDS
        )

    def test_signup_exports_follow_the_signup_package(self) -> None:
        for name in (
            "EventSignupSerializer",
            "OrgSignupLedgerEntrySerializer",
            "SignupLedgerEntrySerializer",
            "_history_user",
        ):
            with self.subTest(name=name):
                self.assertIs(
                    getattr(serializers, name), getattr(signup_serializers, name)
                )
