from django.urls import URLPattern, path

from discordbot.server_management import internal_views as views

urlpatterns: list[URLPattern] = [
    path("orgs/", views.orgs, name="internal_dsm_orgs"),
    path(
        "orgs/<int:org_id>/lease/",
        views.acquire_lease,
        name="internal_dsm_lease",
    ),
    path(
        "orgs/<int:org_id>/lease/<str:lease_id>/",
        views.release_lease,
        name="internal_dsm_lease_release",
    ),
    path(
        "orgs/<int:org_id>/generation/",
        views.generation,
        name="internal_dsm_generation",
    ),
    path(
        "orgs/<int:org_id>/plan/",
        views.sync_plan,
        name="internal_dsm_plan",
    ),
    path(
        "orgs/<int:org_id>/sync-result/",
        views.sync_result,
        name="internal_dsm_sync_result",
    ),
    path(
        "orgs/<int:org_id>/pending/",
        views.clear_pending,
        name="internal_dsm_pending",
    ),
    path(
        "revocations/<int:revocation_id>/",
        views.revocation_plan,
        name="internal_dsm_revocation",
    ),
    path(
        "revocations/<int:revocation_id>/lease/",
        views.acquire_revocation_lease,
        name="internal_dsm_revocation_lease",
    ),
    path(
        "revocations/<int:revocation_id>/lease/<str:lease_id>/",
        views.release_revocation_lease,
        name="internal_dsm_revocation_lease_release",
    ),
    path(
        "revocations/<int:revocation_id>/result/",
        views.revocation_result,
        name="internal_dsm_revocation_result",
    ),
]
