"""Functions for Captain's Mode hero draft."""

import random
from datetime import datetime

from django.db import transaction
from django.utils import timezone
from opentelemetry import trace

from draft.models import (
    DraftTeam,
    HeroDraft,
    HeroDraftEvent,
    HeroDraftRound,
    HeroDraftState,
)
from draft.rules import get_draft_rules
from draft.services.configuration.creation import create_draft_for_game
from draft.services.configuration.errors import SubmissionError
from draft.services.heroes import get_available_heroes  # noqa: F401
from draft.tasks.draft_tick import evaluate_client_pick_time
from telemetry.logging import get_logger
from tournament.models import Game, Team

log = get_logger(__name__)
tracer = trace.get_tracer(__name__)


def new_herodraft_for_game(game: Game) -> HeroDraft:
    """Return the game's draft, creating it from the owner configuration."""
    return create_draft_for_game(game.pk)


def build_draft_rounds(
    draft: HeroDraft, first_team: DraftTeam, second_team: DraftTeam
) -> None:
    """Create planned rounds from the draft's resolved rules."""
    rounds_to_create: list[HeroDraftRound] = []

    for round_number, (is_first, action_type) in enumerate(
        get_draft_rules(draft).sequence, start=1
    ):
        team = first_team if is_first else second_team
        rounds_to_create.append(
            HeroDraftRound(
                draft=draft,
                draft_team=team,
                round_number=round_number,
                action_type=action_type,
                state="planned",
                grace_time_ms=draft.grace_time_ms,
            )
        )

    HeroDraftRound.objects.bulk_create(rounds_to_create)


def trigger_roll(draft: HeroDraft, actor_team: DraftTeam) -> DraftTeam:
    """
    Perform the coin flip to determine who chooses first.

    Returns the winning DraftTeam.
    """
    with transaction.atomic():
        draft = HeroDraft.objects.select_for_update().get(id=draft.id)
        teams = list(draft.draft_teams.all())
        winner = random.choice(teams)

        draft.roll_winner = winner
        draft.state = HeroDraftState.CHOOSING
        draft.save()

        HeroDraftEvent.objects.create(
            draft=draft,
            event_type="roll_result",
            draft_team=winner,
            metadata={
                "triggered_by": actor_team.id,
                "winner_id": winner.id,
                "winner_captain": winner.captain.username if winner.captain else None,
            },
        )

        return winner


def submit_choice(
    draft: HeroDraft, team: DraftTeam, choice_type: str, value: str
) -> None:
    """
    Submit a choice for pick order or side.

    Args:
        choice_type: "pick_order" or "side"
        value: "first"/"second" for pick_order, "radiant"/"dire" for side
    """
    with transaction.atomic():
        draft = HeroDraft.objects.nocache().select_for_update().get(id=draft.id)
        get_draft_rules(draft)
        team = DraftTeam.objects.select_for_update().get(id=team.id)
        other_team = draft.draft_teams.exclude(id=team.id).select_for_update().first()

        if choice_type == "pick_order":
            team.is_first_pick = value == "first"
            other_team.is_first_pick = value != "first"
        elif choice_type == "side":
            team.is_radiant = value == "radiant"
            other_team.is_radiant = value != "radiant"

        team.save()
        other_team.save()

        HeroDraftEvent.objects.create(
            draft=draft,
            event_type="choice_made",
            draft_team=team,
            metadata={
                "choice_type": choice_type,
                "value": value,
            },
        )

        teams = list(draft.draft_teams.all())
        all_choices_made = all(
            t.is_first_pick is not None and t.is_radiant is not None for t in teams
        )

        if all_choices_made:
            first_team = next(t for t in teams if t.is_first_pick)
            second_team = next(t for t in teams if not t.is_first_pick)
            build_draft_rounds(draft, first_team, second_team)

            draft.state = HeroDraftState.DRAFTING
            draft.save()

            first_round = draft.rounds.first()
            first_round.state = "active"
            first_round.started_at = timezone.now()
            first_round.save()


def _evaluate_client_pick_time(
    server_now: datetime, client_picked_at: datetime | None, draft_id: int
) -> tuple[datetime, str, int | None]:
    return evaluate_client_pick_time(
        server_now,
        client_picked_at,
        draft_id,
        system="herodraft",
        subsystem="timing",
    )


MAX_HERO_ID = 32767


def _reject(
    code: str, detail: str, draft_id: int, *, forbidden: bool = False
) -> SubmissionError:
    log.info(
        "pick_rejected",
        system="herodraft",
        subsystem="pick",
        draft_id=draft_id,
        code=code,
    )
    return SubmissionError(code, detail, forbidden=forbidden)


def _validate_submission(
    draft: HeroDraft,
    team: DraftTeam,
    hero_id: int,
    actor_user_id: int | None,
    system_actor: bool,
) -> HeroDraftRound:
    if draft.state != HeroDraftState.DRAFTING:
        raise _reject(
            "draft_not_drafting",
            f"Cannot submit pick in state '{draft.state}'",
            draft.id,
        )
    rules = get_draft_rules(draft)
    if team.draft_id != draft.id:
        raise _reject(
            "team_not_in_draft", "Team does not belong to this draft", draft.id
        )
    if not system_actor:
        captain_id = (
            Team.objects.nocache()
            .filter(pk=team.tournament_team_id)
            .values_list("captain_id", flat=True)
            .first()
        )
        if captain_id is None or captain_id != actor_user_id:
            raise _reject(
                "not_draft_captain",
                "You are not this team's captain",
                draft.id,
                forbidden=True,
            )
    current_round = (
        draft.rounds.nocache().select_for_update().filter(state="active").first()
    )
    if not current_round:
        raise _reject("no_active_round", "No active round", draft.id)
    if current_round.draft_team_id != team.id:
        raise _reject("not_your_turn", "Not your turn", draft.id)
    steps = rules.sequence
    if (
        current_round.started_at is None
        or team.is_first_pick is None
        or not 1 <= current_round.round_number <= len(steps)
        or steps[current_round.round_number - 1]
        != (team.is_first_pick, current_round.action_type)
    ):
        raise _reject(
            "round_configuration_mismatch",
            "Active round does not match the draft configuration",
            draft.id,
        )
    if hero_id not in rules.hero_ids:
        raise _reject(
            "hero_not_eligible", "Hero is not eligible in this draft", draft.id
        )
    if draft.rounds.nocache().filter(hero_id=hero_id).exists():
        raise _reject("hero_unavailable", "Hero already picked or banned", draft.id)
    return current_round


def submit_pick(
    draft: HeroDraft,
    team: DraftTeam,
    hero_id: int,
    client_picked_at: datetime | None = None,
    *,
    actor_user_id: int | None,
    system_actor: bool = False,
) -> HeroDraftRound:
    """
    Submit a hero pick or ban for the current round.

    Human callers pass the acting user's ID, which must match the team's
    current captain under the draft lock. Only server-side timeout code
    passes ``system_actor=True`` with no user.

    Args:
        client_picked_at: Optional datetime from the client (browser
            `Date.now()` at confirm, in SERVER-clock reference via the
            offset learned from tick.server_time). Trusted when within
            2s of server now; otherwise we fall back to server-receive
            time and log a `pick_time_*` warning.

    Returns the completed round.
    """
    if type(hero_id) is not int or not 1 <= hero_id <= MAX_HERO_ID:
        raise _reject("invalid_hero_id", "hero_id must be an integer", draft.id)
    if (
        type(system_actor) is not bool
        or system_actor != (actor_user_id is None)
        or (actor_user_id is not None and type(actor_user_id) is not int)
    ):
        raise _reject(
            "invalid_actor", "Submission actor is invalid", draft.id, forbidden=True
        )
    span = tracer.start_as_current_span(
        "herodraft.submit_pick",
        attributes={
            "ws.draft_id": draft.id,
            "draft.team_id": team.id,
            "draft.hero_id": hero_id,
            "draft.client_picked_at": (
                client_picked_at.isoformat() if client_picked_at else "none"
            ),
        },
    )
    with span as active_span, transaction.atomic():
        draft = HeroDraft.objects.nocache().select_for_update().get(id=draft.id)
        team = DraftTeam.objects.nocache().select_for_update().get(id=team.id)
        current_round = _validate_submission(
            draft, team, hero_id, actor_user_id, system_actor
        )

        now = timezone.now()
        effective_pick_time, pick_time_source, pick_time_age_ms = (
            _evaluate_client_pick_time(now, client_picked_at, draft.id)
        )

        elapsed_ms = int(
            (effective_pick_time - current_round.started_at).total_seconds() * 1000
        )

        if elapsed_ms < 0:
            # `started_at` is in the future relative to our pick time.
            # Possible causes: server clock jump backwards, manual DB
            # tampering, or a race where the pick lands before the round
            # was marked active. Clamp to 0 to keep the math sane.
            log.error(
                "pick_elapsed_negative",
                system="herodraft",
                subsystem="timing",
                draft_id=draft.id,
                round_started_at=current_round.started_at.isoformat(),
                pick_time=effective_pick_time.isoformat(),
                elapsed_ms=elapsed_ms,
            )
            elapsed_ms = 0

        grace_used = min(elapsed_ms, current_round.grace_time_ms)
        # Floor reserve consumption to whole seconds so sub-second
        # over-grace (typically network jitter) doesn't nibble reserve.
        over_grace_ms = max(0, elapsed_ms - current_round.grace_time_ms)
        reserve_used = (over_grace_ms // 1000) * 1000 if draft.timer_enabled else 0

        reserve_before = team.reserve_time_remaining

        if reserve_used > reserve_before:
            # Captain ran out of reserve mid-round; auto-pick should
            # have fired but didn't. Almost always means the tick
            # broadcaster wasn't running for this draft (no captains
            # connected, lock contention, crashed loop).
            log.warning(
                "pick_reserve_exhausted",
                system="herodraft",
                subsystem="timing",
                draft_id=draft.id,
                team_id=team.id,
                reserve_used_ms=reserve_used,
                reserve_before_ms=reserve_before,
                elapsed_ms=elapsed_ms,
            )

        team.reserve_time_remaining = max(0, reserve_before - reserve_used)
        team.save()

        active_span.set_attribute("draft.round_number", current_round.round_number)
        active_span.set_attribute("draft.action_type", current_round.action_type)
        active_span.set_attribute("draft.elapsed_ms", elapsed_ms)
        active_span.set_attribute("draft.grace_used_ms", grace_used)
        active_span.set_attribute("draft.reserve_used_ms", reserve_used)
        active_span.set_attribute("draft.reserve_before_ms", reserve_before)
        active_span.set_attribute("draft.reserve_after_ms", team.reserve_time_remaining)
        active_span.set_attribute("draft.pick_time_source", pick_time_source)
        if pick_time_age_ms is not None:
            active_span.set_attribute("draft.pick_time_age_ms", pick_time_age_ms)

        # Central diagnostic log — every pick emits one of these with
        # the full timing context. Query by event=pick_submitted in
        # Loki to walk the entire draft's pick history with one filter.
        log.info(
            "pick_submitted",
            system="herodraft",
            subsystem="pick",
            draft_id=draft.id,
            round_number=current_round.round_number,
            action_type=current_round.action_type,
            team_id=team.id,
            hero_id=hero_id,
            round_started_at=current_round.started_at.isoformat(),
            server_now=now.isoformat(),
            effective_pick_time=effective_pick_time.isoformat(),
            elapsed_ms=elapsed_ms,
            grace_time_ms=current_round.grace_time_ms,
            grace_used_ms=grace_used,
            reserve_used_ms=reserve_used,
            reserve_before_ms=reserve_before,
            reserve_after_ms=team.reserve_time_remaining,
            pick_time_source=pick_time_source,
            pick_time_age_ms=pick_time_age_ms,
        )

        current_round.hero_id = hero_id
        current_round.state = "completed"
        current_round.completed_at = now
        current_round.save()

        HeroDraftEvent.objects.create(
            draft=draft,
            event_type="hero_selected",
            draft_team=team,
            metadata={
                "round_number": current_round.round_number,
                "hero_id": hero_id,
                "action_type": current_round.action_type,
                "time_elapsed_ms": elapsed_ms,
                "reserve_used_ms": reserve_used,
                # Per-pick timing provenance — supports replay/debug of
                # any specific pick. `pick_time_source` is "client" when
                # we trusted client_picked_at, "server_now" otherwise.
                # `pick_time_age_ms` is the client→server delta (or null
                # when no client timestamp was supplied).
                "pick_time_source": pick_time_source,
                "pick_time_age_ms": pick_time_age_ms,
            },
        )

        next_round = draft.rounds.filter(state="planned").first()
        if next_round:
            next_round.state = "active"
            next_round.started_at = timezone.now()
            next_round.save()

            HeroDraftEvent.objects.create(
                draft=draft,
                event_type="round_started",
                draft_team=next_round.draft_team,
                metadata={
                    "round_number": next_round.round_number,
                    "action_type": next_round.action_type,
                },
            )
            log.info(
                "round_started",
                system="herodraft",
                subsystem="round",
                draft_id=draft.id,
                round_number=next_round.round_number,
                action_type=next_round.action_type,
                team_id=next_round.draft_team_id,
                started_at=next_round.started_at.isoformat(),
            )
            active_span.set_attribute(
                "draft.next_round_number", next_round.round_number
            )
        else:
            draft.state = HeroDraftState.COMPLETED
            draft.save()

            HeroDraftEvent.objects.create(
                draft=draft, event_type="draft_completed", metadata={}
            )
            log.info(
                "draft_completed",
                system="herodraft",
                subsystem="state",
                draft_id=draft.id,
                total_rounds=draft.rounds.count(),
            )
            active_span.set_attribute("draft.completed", True)

        return current_round


def auto_random_pick(draft: HeroDraft, team: DraftTeam) -> HeroDraftRound:
    """Auto-pick a random available hero when time runs out."""
    available = get_available_heroes(draft)
    if not available:
        raise SubmissionError("no_available_heroes", "No heroes available")

    hero_id = random.choice(available)

    HeroDraftEvent.objects.create(
        draft=draft,
        event_type="round_timeout",
        draft_team=team,
        metadata={"auto_picked_hero": hero_id},
    )

    return submit_pick(draft, team, hero_id, actor_user_id=None, system_actor=True)
