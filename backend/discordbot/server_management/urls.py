from django.urls import path

from discordbot.server_management import views, views_checks

urlpatterns = [
    path("", views.server_management_config, name="discord-server-management"),
    path(
        "checks/",
        views_checks.server_management_checks,
        name="discord-server-management-checks",
    ),
    path(
        "roles/", views.server_management_roles, name="discord-server-management-roles"
    ),
    path(
        "categories/",
        views.server_management_categories,
        name="discord-server-management-categories",
    ),
    path(
        "categories/<int:cat_pk>/",
        views.server_management_category,
        name="discord-server-management-category",
    ),
    path(
        "categories/<int:cat_pk>/include/",
        views.server_management_category_include,
        name="discord-server-management-category-include",
    ),
    path("sync/", views.server_management_sync, name="discord-server-management-sync"),
    path(
        "reset/", views.server_management_reset, name="discord-server-management-reset"
    ),
]
