import itertools
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from events.models import Event
from org.models import Organization

_ids = itertools.count(1)


def make_user(*, discord: bool = True) -> CustomUser:
    n = next(_ids)
    user = CustomUser.objects.create_user(username=f"notify_user_{n}", password="x")
    if discord:
        user.discordId = str(970_000_000_000_000_000 + n)
        user.save(update_fields=["discordId"])
    return user


def make_org(name: str = "") -> Organization:
    return Organization.objects.create(name=name or f"Notify Org {next(_ids)}")


def make_event(org: Organization, owner: CustomUser) -> Event:
    return Event.objects.create(
        organization=org,
        name=f"Notify Event {next(_ids)}",
        scheduled_at=timezone.now() + timedelta(days=3),
        created_by=owner,
    )


class NotificationTestCase(TestCase):
    org: Organization
    user: CustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = make_user()
        cls.org = make_org()
