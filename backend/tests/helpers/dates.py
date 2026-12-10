"""Timezone-aware dates for test fixtures."""

from datetime import date, datetime, time

from django.utils import timezone


def aware_midnight(day: date) -> datetime:
    return timezone.make_aware(
        datetime.combine(day, time.min), timezone.get_default_timezone()
    )
