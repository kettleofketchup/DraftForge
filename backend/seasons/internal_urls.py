from django.urls import path

from seasons.views import internal

urlpatterns = [
    path("notices/sweep/", internal.sweep),
    path("notices/<int:notice_id>/plan/", internal.plan),
    path("notices/<int:notice_id>/channel-start/", internal.channel_start),
    path("notices/<int:notice_id>/finish/", internal.finish),
]
