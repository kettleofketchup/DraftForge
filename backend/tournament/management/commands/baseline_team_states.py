from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from telemetry.logging import get_logger
from tournament.models import Team, TeamState
from tournament.models.team_state import TeamStateOrigin
from tournament.services.team_state_recording import ensure_current_team_state

log = get_logger(__name__)


class Command(BaseCommand):
    help = (
        "Record a rollout_baseline state for every team that has no recorded "
        "state yet. Safe to re-run; teams already recorded are left untouched."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--batch-size", type=int, default=100)

    def handle(self, *args: Any, **options: Any) -> None:
        batch_size: int = options["batch_size"]
        if batch_size < 1:
            raise CommandError("--batch-size must be at least 1.")
        started_at = timezone.now()
        log.info(
            "team_state_baseline_started",
            system="tournament",
            subsystem="team_states",
            batch_size=batch_size,
        )
        baselined = 0
        vanished = 0
        last_pk = 0
        while True:
            batch = list(
                Team.objects.nocache()
                .filter(pk__gt=last_pk)
                .exclude(
                    pk__in=TeamState.objects.values("team_identity_id"),
                )
                .order_by("pk")
                .values_list("pk", flat=True)[:batch_size]
            )
            if not batch:
                break
            for team_id in batch:
                last_pk = team_id
                try:
                    with transaction.atomic():
                        team = (
                            Team.objects.nocache()
                            .select_for_update()
                            .filter(pk=team_id)
                            .first()
                        )
                        if team is None:
                            vanished += 1
                            continue
                        prior = TeamState.objects.filter(
                            team_identity_id=team_id
                        ).exists()
                        state = ensure_current_team_state(
                            team, origin=TeamStateOrigin.ROLLOUT_BASELINE
                        )
                except Exception as exc:
                    log.error(
                        "team_state_baseline_failed",
                        system="tournament",
                        subsystem="team_states",
                        team_id=team_id,
                        baselined=baselined,
                        error=repr(exc),
                    )
                    raise CommandError(
                        f"Baseline stopped at team {team_id} after {baselined} "
                        "new states; re-run to resume."
                    ) from exc
                if not prior and state.origin == TeamStateOrigin.ROLLOUT_BASELINE:
                    baselined += 1
        finished_at = timezone.now()
        total = Team.objects.nocache().count()
        recorded = (
            TeamState.objects.filter(
                team_identity_id__in=Team.objects.nocache().values("pk")
            )
            .values("team_identity_id")
            .distinct()
            .count()
        )
        log.info(
            "team_state_baseline_finished",
            system="tournament",
            subsystem="team_states",
            baselined=baselined,
            already_recorded=recorded - baselined,
            vanished=vanished,
            uncaptured=total - recorded,
        )
        self.stdout.write(
            f"started_at={started_at.isoformat()} "
            f"finished_at={finished_at.isoformat()} teams={total} "
            f"baselined={baselined} already_recorded={recorded - baselined} "
            f"vanished={vanished} uncaptured={total - recorded}"
        )
        self.stdout.write(
            "No history before each state's recorded_at is covered; draft "
            "rounds and games played earlier stay unavailable."
        )
