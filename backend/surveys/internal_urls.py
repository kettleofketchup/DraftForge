from django.urls import path

from surveys.views import internal

urlpatterns = [
    path("reconcile/", internal.reconcile),
    path("export-dispatch/", internal.export_dispatch),
    path("dm-plan/", internal.dm_plan),
    path("dm-authorize/", internal.dm_authorize),
    path("dm-finalize/", internal.dm_finalize),
]
