from collections.abc import Iterable
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotAuthenticated

from seasons import errors
from seasons.log_actions import SeasonLogAction
from seasons.models import RescheduleProposal, Season, SeasonMatch
from seasons.models.choices import MatchStatus, ProposalStatus
from seasons.notices.emit import NoticeItem, emit, emit_many, time_changed_item
from seasons.notices.reminders import catch_up_items
from seasons.notices.schemas import NoticeFacts
from seasons.permissions import MatchViewer, build_match_viewer
from seasons.services.audit import Actor, actor_id, log_season
from seasons.services.guards import (
    lock_match,
    match_closed_error,
    match_ready_error,
    raise_if,
    season_live_error,
    staff_denial,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

RESCHEDULE_FROZEN = "Match times can only change while the season is live."
MIN_LEAD = timedelta(hours=1)


def supersede_pending(match: SeasonMatch) -> None:
    supersede_pending_for([match.pk])


def supersede_pending_for(match_ids: Iterable[int]) -> int:
    ids = list(match_ids)
    if not ids:
        return 0
    return RescheduleProposal.objects.filter(
        match_id__in=ids, status=ProposalStatus.PENDING
    ).update(status=ProposalStatus.SUPERSEDED)


def pending_proposal(match: SeasonMatch) -> RescheduleProposal | None:
    cached = getattr(match, "pending_proposals", None)
    if cached is not None:
        return cached[0] if cached else None
    return RescheduleProposal.objects.filter(
        match_id=match.pk, status=ProposalStatus.PENDING
    ).first()


def _captain_denied(detail: str) -> APIException:
    return errors.season_denied(errors.NOT_CAPTAIN, detail)


def _window_violation(detail: str) -> APIException:
    return errors.season_error(errors.WINDOW_VIOLATION, detail)


def _open_match_error(
    match: SeasonMatch, season: Season, now: datetime
) -> APIException | None:
    error = season_live_error(season, RESCHEDULE_FROZEN) or match_ready_error(match)
    if error is not None:
        return error
    if match.status != MatchStatus.SCHEDULED:
        return match_closed_error()
    if match.scheduled_at is None or match.default_slot_at is None:
        return errors.season_error(
            errors.NOT_SCHEDULED, "This match has no scheduled time; staff set it."
        )
    if now >= match.scheduled_at:
        return _window_violation("The match time has already passed.")
    return None


def _proposal_closed(proposal: RescheduleProposal) -> APIException | None:
    if proposal.status != ProposalStatus.PENDING:
        return errors.season_error(
            errors.PROPOSAL_CLOSED, "This proposal is no longer pending."
        )
    return None


def propose_denial(
    viewer: MatchViewer, match: SeasonMatch, season: Season, now: datetime
) -> APIException | None:
    if not viewer.authenticated:
        return NotAuthenticated()
    if not viewer.is_party_captain(match):
        return _captain_denied("Only a captain of either team can propose a time.")
    error = _open_match_error(match, season, now)
    if error is not None:
        return error
    if pending_proposal(match) is not None:
        return errors.season_error(
            errors.PROPOSAL_PENDING, "This match already has a pending proposal."
        )
    return None


def respond_denial(
    viewer: MatchViewer,
    proposal: RescheduleProposal,
    match: SeasonMatch,
    season: Season,
    now: datetime,
) -> APIException | None:
    if not viewer.authenticated:
        return NotAuthenticated()
    party = {match.team_a_id, match.team_b_id} & viewer.captain_team_ids
    if not party - {proposal.proposed_by_team_id}:
        return _captain_denied("Only the other team's captain can answer.")
    return _open_match_error(match, season, now) or _proposal_closed(proposal)


def withdraw_denial(
    viewer: MatchViewer,
    proposal: RescheduleProposal,
    match: SeasonMatch,
    season: Season,
) -> APIException | None:
    if not viewer.authenticated:
        return NotAuthenticated()
    if proposal.proposed_by_team_id not in viewer.captain_team_ids:
        return _captain_denied("Only the proposing team's captain can withdraw.")
    error = season_live_error(season, RESCHEDULE_FROZEN) or match_ready_error(match)
    if error is not None:
        return error
    if match.status != MatchStatus.SCHEDULED:
        return match_closed_error()
    return _proposal_closed(proposal)


def can_propose(
    viewer: MatchViewer, match: SeasonMatch, season: Season, now: datetime
) -> bool:
    return propose_denial(viewer, match, season, now) is None


def can_respond(
    viewer: MatchViewer, match: SeasonMatch, season: Season, now: datetime
) -> bool:
    proposal = pending_proposal(match)
    if proposal is None:
        return False
    return respond_denial(viewer, proposal, match, season, now) is None


def can_withdraw(viewer: MatchViewer, match: SeasonMatch, season: Season) -> bool:
    proposal = pending_proposal(match)
    if proposal is None:
        return False
    return withdraw_denial(viewer, proposal, match, season) is None


def _check_time(
    match: SeasonMatch, season: Season, at: datetime, now: datetime
) -> None:
    if at < now + MIN_LEAD:
        raise _window_violation("The new time must be at least an hour from now.")
    assert match.default_slot_at is not None
    window = timedelta(days=season.reschedule_window_days)
    if abs(at - match.default_slot_at) > window:
        raise _window_violation(
            f"The new time must be within {season.reschedule_window_days} days "
            "of the default match slot."
        )


def _lock_proposal(
    proposal: RescheduleProposal,
) -> tuple[RescheduleProposal, SeasonMatch]:
    match = lock_match(proposal.match)
    locked = RescheduleProposal.objects.select_for_update().get(pk=proposal.pk)
    locked.match = match
    return locked, match


def _log(event: str, match: SeasonMatch, actor: Actor, **fields: object) -> None:
    log.info(
        event,
        system="seasons",
        subsystem="reschedule",
        season_id=match.season_id,
        match_id=match.pk,
        actor_id=actor_id(actor),
        **fields,
    )


def _announce_move(
    match: SeasonMatch,
    before: datetime | None,
    actor: Actor,
    now: datetime,
    *,
    by_staff: bool,
) -> None:
    """A first time is not a move, but may still need a late reminder."""
    if before == match.scheduled_at:
        return
    items: list[NoticeItem] = []
    if before is not None:
        items.append(time_changed_item(match, before, actor, now, by_staff=by_staff))
    items += catch_up_items(match.season, [match], now, moved=before is not None)
    emit_many(match.season, items)


def propose(
    match: SeasonMatch,
    actor: Actor,
    proposed_at: datetime,
    *,
    now: datetime | None = None,
) -> RescheduleProposal:
    now = now or timezone.now()
    with transaction.atomic():
        m = lock_match(match)
        viewer = build_match_viewer(actor, m.season)
        raise_if(propose_denial(viewer, m, m.season, now))
        _check_time(m, m.season, proposed_at, now)
        team_id = next(
            t for t in (m.team_a_id, m.team_b_id) if t in viewer.captain_team_ids
        )
        try:
            with transaction.atomic():
                proposal = RescheduleProposal.objects.create(
                    match=m,
                    proposed_by_team_id=team_id,
                    proposed_by=actor,
                    proposed_at=proposed_at,
                )
        except IntegrityError as exc:
            raise errors.season_error(
                errors.PROPOSAL_PENDING, "This match already has a pending proposal."
            ) from exc
        log_season(
            m.season,
            actor,
            SeasonLogAction.RESCHEDULE_PROPOSED,
            details={
                "match_id": m.pk,
                "proposal_id": proposal.pk,
                "proposed_at": proposed_at.isoformat(),
                "scheduled_at": m.scheduled_at.isoformat() if m.scheduled_at else None,
            },
        )
        emit(
            m.season,
            NoticeItem(
                key="season.reschedule_proposed",
                unique=str(proposal.pk),
                facts=NoticeFacts(
                    match_id=m.pk, proposal_id=proposal.pk, actor_id=actor_id(actor)
                ),
            ),
        )
    _log("season_reschedule_proposed", m, actor, proposal_id=proposal.pk)
    return proposal


def respond(
    proposal: RescheduleProposal,
    actor: Actor,
    accept: bool,
    *,
    now: datetime | None = None,
) -> RescheduleProposal:
    now = now or timezone.now()
    with transaction.atomic():
        p, m = _lock_proposal(proposal)
        viewer = build_match_viewer(actor, m.season)
        raise_if(respond_denial(viewer, p, m, m.season, now))
        before = m.scheduled_at
        if accept:
            _check_time(m, m.season, p.proposed_at, now)
            m.scheduled_at = p.proposed_at
            m.save(update_fields=["scheduled_at"])
        p.status = ProposalStatus.ACCEPTED if accept else ProposalStatus.DECLINED
        p.responded_by = actor
        p.responded_at = now
        p.save(update_fields=["status", "responded_by", "responded_at"])
        log_season(
            m.season,
            actor,
            SeasonLogAction.RESCHEDULE_RESPONDED,
            details={
                "match_id": m.pk,
                "proposal_id": p.pk,
                "status": p.status,
                "before": before.isoformat() if before else None,
                "after": m.scheduled_at.isoformat() if m.scheduled_at else None,
            },
        )
        if accept:
            _announce_move(m, before, actor, now, by_staff=False)
        else:
            emit(
                m.season,
                NoticeItem(
                    key="season.reschedule_declined",
                    unique=str(p.pk),
                    facts=NoticeFacts(
                        match_id=m.pk,
                        proposal_id=p.pk,
                        actor_id=actor_id(actor),
                        scheduled_at=m.scheduled_at,
                    ),
                ),
            )
    _log("season_reschedule_responded", m, actor, proposal_id=p.pk, status=p.status)
    return p


def withdraw(proposal: RescheduleProposal, actor: Actor) -> RescheduleProposal:
    with transaction.atomic():
        p, m = _lock_proposal(proposal)
        viewer = build_match_viewer(actor, m.season)
        raise_if(withdraw_denial(viewer, p, m, m.season))
        p.status = ProposalStatus.WITHDRAWN
        p.save(update_fields=["status"])
        log_season(
            m.season,
            actor,
            SeasonLogAction.RESCHEDULE_WITHDRAWN,
            details={"match_id": m.pk, "proposal_id": p.pk},
        )
    _log("season_reschedule_withdrawn", m, actor, proposal_id=p.pk)
    return p


def staff_set_time(
    match: SeasonMatch,
    actor: Actor,
    scheduled_at: datetime,
    *,
    now: datetime | None = None,
) -> SeasonMatch:
    now = now or timezone.now()
    with transaction.atomic():
        m = lock_match(match)
        viewer = build_match_viewer(actor, m.season)
        raise_if(staff_denial(viewer, m))
        raise_if(season_live_error(m.season, RESCHEDULE_FROZEN) or match_ready_error(m))
        if m.status != MatchStatus.SCHEDULED:
            raise match_closed_error()
        before = m.scheduled_at
        m.scheduled_at = scheduled_at
        m.save(update_fields=["scheduled_at"])
        superseded = supersede_pending_for([m.pk])
        log_season(
            m.season,
            actor,
            SeasonLogAction.MATCH_SCHEDULED,
            details={
                "match_id": m.pk,
                "before": before.isoformat() if before else None,
                "after": scheduled_at.isoformat(),
                "superseded": superseded,
            },
        )
        _announce_move(m, before, actor, now, by_staff=True)
    _log("season_match_scheduled", m, actor, superseded=superseded)
    return m
