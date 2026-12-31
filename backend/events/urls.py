from django.urls import include, path
from rest_framework.routers import DefaultRouter

from events.signups.views import EventSignupViewSet
from events.views import (
    EventRepeaterViewSet,
    EventTeamViewSet,
    EventViewSet,
    OrgEventDefaultsViewSet,
)
from events.views.rosters import EventRosterSeatViewSet

router = DefaultRouter()
router.register(r"defaults", OrgEventDefaultsViewSet, basename="event-defaults")
router.register(r"repeaters", EventRepeaterViewSet, basename="event-repeater")
router.register(r"roster-seats", EventRosterSeatViewSet, basename="event-roster-seat")
router.register(r"signups", EventSignupViewSet, basename="event-signup")
router.register(r"teams", EventTeamViewSet, basename="event-team")
router.register(r"", EventViewSet, basename="event")

urlpatterns = [path("", include(router.urls))]
