from __future__ import annotations

from typing import Any

from cacheops import cached_as
from django.db.models import QuerySet
from rest_framework import generics, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from app.permissions import IsStaff
from tournament.models import Game, Team, Tournament
from tournament.permissions import CanManageGame, can_manage_game
from tournament.serializers.game import GameSerializer
from user.models import BaseUserProfile, DotaUserProfile


def _check_game_destination(user: CustomUser, serializer: GameSerializer) -> None:
    # GameSerializer maps tournament_id to tournament. Check the validated
    # destination on both creation routes and on moves between tournaments.
    tournament = serializer.validated_data.get("tournament")
    if not can_manage_game(user, Game(tournament=tournament)):
        raise PermissionDenied("You do not have permission to create games here.")


class GameCreateView(generics.CreateAPIView):
    serializer_class = GameSerializer
    permission_classes = [IsAuthenticated]

    def perform_create(self, serializer: GameSerializer) -> None:
        _check_game_destination(self.request.user, serializer)
        serializer.save()


class GameView(viewsets.ModelViewSet):
    serializer_class = GameSerializer
    queryset = Game.objects.all()
    http_method_names = [
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "head",
        "options",
        "trace",
    ]

    def get_queryset(self) -> QuerySet[Game]:
        return Game.objects.select_related(
            "radiant_team",
            "dire_team",
            "winning_team",
            "herodraft",
            "active_lineup__radiant_state",
            "active_lineup__dire_state",
        )

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        cache_key = f"game_list:{request.get_full_path()}"

        @cached_as(
            Game.objects.all(),
            Team,
            Tournament,
            CustomUser,
            BaseUserProfile,
            DotaUserProfile,
            extra=cache_key,
            timeout=60 * 10,
        )
        def get_data() -> Any:
            queryset = self.filter_queryset(self.get_queryset())
            serializer = self.get_serializer(queryset, many=True)
            return serializer.data

        data = get_data()
        return Response(data)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        pk = kwargs["pk"]
        cache_key = f"game_detail:{pk}"

        @cached_as(
            Game.objects.filter(pk=pk),
            Team,
            Tournament,
            CustomUser,
            BaseUserProfile,
            DotaUserProfile,
            extra=cache_key,
            timeout=60 * 10,
        )
        def get_data() -> Any:
            instance = self.get_object()
            serializer = self.get_serializer(instance)
            return serializer.data

        data = get_data()
        return Response(data)

    def patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.partial_update(request, *args, **kwargs)

    def get_permissions(self) -> list[BasePermission]:
        if self.action == "list":
            self.permission_classes = [IsStaff]
        elif self.request.method == "GET":
            self.permission_classes = [AllowAny]
        elif self.action in ["update", "partial_update", "destroy"]:
            self.permission_classes = [CanManageGame]
        else:
            # perform_create checks the destination tournament.
            self.permission_classes = [IsAuthenticated]
        return super(GameView, self).get_permissions()

    def perform_create(self, serializer: GameSerializer) -> None:
        _check_game_destination(self.request.user, serializer)
        serializer.save()

    def perform_update(self, serializer: GameSerializer) -> None:
        destination = serializer.validated_data.get("tournament")
        if destination and destination.pk != serializer.instance.tournament_id:
            _check_game_destination(self.request.user, serializer)
        serializer.save()
