from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.db import models, router, transaction

from common.cache_utils import invalidate_obj
from tournament.models.game_lineup import LineupStatus
from tournament.services.game_lifecycle import (
    LIFECYCLE_FIELDS,
    SIDE_FIELDS,
    TRACKED_GAME_FIELDS,
    LineupError,
    field_names,
    game_row_writes_owned,
    save_game_transition,
)
from tournament.services.team_state_deletion import deletion_collector_active

if TYPE_CHECKING:
    from tournament.models.team import Team


class GameQuerySet(models.QuerySet):
    def update(self, **kwargs: Any) -> int:
        names = field_names(kwargs)
        if not names & TRACKED_GAME_FIELDS or game_row_writes_owned(self.db):
            return super().update(**kwargs)
        # Detaching a deleted team (collector SET_NULL) keeps the scalar side.
        if (
            names <= SIDE_FIELDS
            and all(value is None for value in kwargs.values())
            and deletion_collector_active(self.db)
        ):
            return super().update(**kwargs)
        if names & LIFECYCLE_FIELDS or any(
            hasattr(value, "resolve_expression") for value in kwargs.values()
        ):
            raise LineupError(
                "lineup_write_requires_service",
                "Game lineup fields change only through the lineup service.",
            )
        with transaction.atomic(using=self.db):
            games = list(self.nocache().select_for_update())
            for game in games:
                for name, value in kwargs.items():
                    setattr(game, name, value)
                game.save(using=self.db, update_fields=list(kwargs))
        return len(games)

    def bulk_update(
        self,
        objs: Iterable["Game"],
        fields: Iterable[str],
        batch_size: int | None = None,
    ) -> int:
        fields = list(fields)
        if field_names(fields) & TRACKED_GAME_FIELDS and not game_row_writes_owned(
            self.db
        ):
            raise LineupError(
                "lineup_write_requires_service",
                "Game status and teams change only through game saves.",
            )
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def bulk_create(self, objs: Iterable["Game"], **kwargs: Any) -> list["Game"]:
        objs = list(objs)
        if kwargs.get("update_conflicts") or any(
            obj.status != "pending"
            or obj.active_lineup_id is not None
            or obj.lineup_version
            or obj.historical_lineup_status != LineupStatus.LIVE_PREVIEW
            for obj in objs
        ):
            raise LineupError(
                "lineup_write_requires_service",
                "Only pending games without a lineup can be created in bulk.",
            )
        for obj in objs:
            for side in SIDE_FIELDS:
                setattr(obj, f"{side}_identity_id", getattr(obj, f"{side}_id"))
        return super().bulk_create(objs, **kwargs)


class Game(models.Model):
    objects = GameQuerySet.as_manager()

    tournament = models.ForeignKey(
        "tournament.Tournament",
        related_name="games",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    league = models.ForeignKey(
        "league.League",
        related_name="games",
        on_delete=models.CASCADE,
        null=True,
        blank=True,  # Games can belong directly to a league
    )
    round = models.IntegerField(default=1)

    # Bracket positioning fields
    bracket_type = models.CharField(
        max_length=20,
        choices=[
            ("winners", "Winners Bracket"),
            ("losers", "Losers Bracket"),
            ("grand_finals", "Grand Finals"),
            ("swiss", "Swiss"),
        ],
        default="winners",
    )
    elimination_type = models.CharField(
        max_length=10,
        choices=[
            ("single", "Single Elimination"),
            ("double", "Double Elimination"),
            ("swiss", "Swiss"),
        ],
        default="double",
        help_text="single=loser out, double=loser drops to losers bracket, swiss=record-based",
    )
    position = models.IntegerField(
        default=0, help_text="Position within round (0-indexed)"
    )

    # Match flow - which game winner advances to
    next_game = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="source_games",
    )
    next_game_slot = models.CharField(
        max_length=10,
        choices=[("radiant", "Radiant"), ("dire", "Dire")],
        null=True,
        blank=True,
    )

    # Loser path (for double elimination)
    loser_next_game = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="loser_source_games",
        help_text="Game where loser advances to (for double elim rounds)",
    )
    loser_next_game_slot = models.CharField(
        max_length=10,
        choices=[("radiant", "Radiant"), ("dire", "Dire")],
        null=True,
        blank=True,
    )

    # Swiss format tracking
    swiss_record_wins = models.IntegerField(
        default=0, help_text="Team's wins entering this match (Swiss format)"
    )
    swiss_record_losses = models.IntegerField(
        default=0, help_text="Team's losses entering this match (Swiss format)"
    )

    # Match status
    status = models.CharField(
        max_length=20,
        choices=[
            ("pending", "Pending"),
            ("live", "Live"),
            ("completed", "Completed"),
        ],
        default="pending",
    )

    # Steam match ID if it exists (64-bit)
    gameid = models.BigIntegerField(null=True, blank=True)

    radiant_team = models.ForeignKey(
        "tournament.Team",
        related_name="games_as_radiant",
        null=True,
        on_delete=models.SET_NULL,
        blank=True,
    )
    dire_team = models.ForeignKey(
        "tournament.Team",
        related_name="games_as_dire",
        null=True,
        on_delete=models.SET_NULL,
        blank=True,
    )
    winning_team = models.ForeignKey(
        "tournament.Team",
        related_name="games_won",
        null=True,
        on_delete=models.SET_NULL,
        blank=True,
    )

    radiant_team_identity_id = models.PositiveIntegerField(null=True, blank=True)
    dire_team_identity_id = models.PositiveIntegerField(null=True, blank=True)
    winning_team_identity_id = models.PositiveIntegerField(null=True, blank=True)
    active_lineup = models.ForeignKey(
        "tournament.GameLineupRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    lineup_version = models.PositiveIntegerField(default=0)
    historical_lineup_status = models.CharField(
        max_length=32,
        choices=LineupStatus.choices,
        default=LineupStatus.LIVE_PREVIEW,
    )

    def __str__(self) -> str:
        tourn_name = self.tournament.name if self.tournament else "No Tournament"
        radiant = self.radiant_team.name if self.radiant_team else "TBD"
        dire = self.dire_team.name if self.dire_team else "TBD"
        return f"{radiant} vs {dire} in {tourn_name}"

    @property
    def teams(self) -> "list[Team | None]":
        return [self.radiant_team, self.dire_team]

    class Meta:
        db_table = "app_game"
        base_manager_name = "objects"
        default_manager_name = "objects"
        indexes = [
            models.Index(fields=["tournament"]),
            models.Index(fields=["league"]),
            models.Index(fields=["status"]),
            models.Index(fields=["gameid"]),
            models.Index(fields=["radiant_team"]),
            models.Index(fields=["dire_team"]),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if args:
            raise TypeError("Game.save() accepts keyword arguments only.")
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        if game_row_writes_owned(using):
            super().save(**kwargs)
            return
        save_game_transition(self, **kwargs)
        # Self-invalidation via cacheops post_save signal. Explicit
        # cascade keeps the tournament/league cached team lists fresh.
        if self.tournament_id:
            invalidate_obj(self.tournament)
        if self.league_id:
            invalidate_obj(self.league)
