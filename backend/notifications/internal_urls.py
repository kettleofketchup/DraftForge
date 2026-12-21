from django.urls import URLPattern, path

from notifications import internal_views

urlpatterns: list[URLPattern] = [
    path("plan/", internal_views.plan, name="internal_notifications_plan"),
    path(
        "deliveries/",
        internal_views.deliveries,
        name="internal_notifications_deliveries",
    ),
]
