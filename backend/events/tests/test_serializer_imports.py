from django.test import SimpleTestCase

from events import serializers
from events.serializers import events, ready_check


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
            serializers.OrgSignupLedgerEntrySerializer,
            events.OrgSignupLedgerEntrySerializer,
        )
        self.assertIs(serializers._history_user, events._history_user)
        self.assertIs(
            serializers.ONE_OFF_OVERRIDE_FIELDS, events.ONE_OFF_OVERRIDE_FIELDS
        )
