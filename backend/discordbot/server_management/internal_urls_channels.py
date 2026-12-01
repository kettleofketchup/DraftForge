from django.urls import path

from discordbot.server_management import internal_views_channels as views

urlpatterns = [
    path(
        "channels/write-fence/",
        views.write_fence,
        name="internal_dsm_channel_write_fence",
    ),
    path(
        "channels/<str:kind>/<int:pk>/lease/",
        views.scope_lease,
        name="internal_dsm_channel_lease",
    ),
    path(
        "channels/<str:kind>/<int:pk>/lease/<str:lease_id>/",
        views.scope_lease,
        name="internal_dsm_channel_lease_release",
    ),
    path("channels/plan/", views.channel_plan, name="internal_dsm_channel_plan"),
    path("channels/record/", views.channel_record, name="internal_dsm_channel_record"),
    path("channels/due-cleanup/", views.due_cleanup, name="internal_dsm_due_cleanup"),
    path(
        "channels/due-cleanup/<str:lease_id>/",
        views.release_cleanup,
        name="internal_dsm_due_cleanup_release",
    ),
    path("occupancy/", views.occupancy, name="internal_dsm_occupancy"),
    path("jobs/<uuid:job_id>/", views.job_update, name="internal_dsm_job"),
]
