from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING

from django.conf import settings
from django.db import transaction
from django.db.models import Model, Prefetch
from django.utils import timezone

from common.cache_utils import invalidate_after_commit, invalidate_model, invalidate_obj
from common.game import GameType
from league.mmr_sync import sync_league_mmrs_from_org
from org.api_connections.mutations import (
    MmrMutationContext,
    check_expected_revision,
    lock_memberships,
)
from org.api_connections.revisions import record_mmr_change
from org.models import OrgUser, OrgUserGameMmr
from telemetry.logging import get_logger
from tournament.models import Tournament

if TYPE_CHECKING:
    from app.models import CustomUser
    from events.models import Event

log = get_logger(__name__)

DEFAULT_GAME: GameType = GameType.DOTA2
LEAGUE_GAME: GameType = GameType.DOTA2
MMR_BOUNDS: dict[int, tuple[int, int]] = {}
DEFAULT_MMR_BOUNDS: tuple[int, int] = (0, 20000)

_MEMO_ATTR = "_org_mmrs_memo"
_PREFETCH_KEY = "game_mmrs"
_DOTA_FLAG_FIELDS = ["has_active_dota_mmr", "dota_mmr_last_verified"]


class OrgMmrError(ValueError):
    pass


def resolve_game_type(value: int | None) -> GameType:
    if value in GameType.values:
        return GameType(value)
    return DEFAULT_GAME


def game_for_tournament(t: Tournament | None) -> GameType:
    return resolve_game_type(t.game_type if t is not None else None)


def game_for_event(e: Event | None) -> GameType:
    return resolve_game_type(e.game_type if e is not None else None)


def _empty_mmrs() -> dict[int, int]:
    return {game: 0 for game in GameType.values}


def _rows_for(org_user: OrgUser) -> list[OrgUserGameMmr]:
    cache = getattr(org_user, "_prefetched_objects_cache", {})
    if _PREFETCH_KEY in cache:
        return list(cache[_PREFETCH_KEY])
    log.warning(
        "org_mmr_unprefetched",
        system="org",
        subsystem="mmr",
        org_user_id=org_user.pk,
    )
    if settings.RUNNING_TESTS:
        raise AssertionError(
            f"org MMR read on OrgUser {org_user.pk} without game_mmrs prefetch"
        )
    return list(OrgUserGameMmr.objects.filter(org_user_id=org_user.pk))


def get_org_mmrs(org_user: OrgUser | None) -> dict[int, int]:
    if org_user is None:
        return _empty_mmrs()
    memo: dict[int, int] | None = getattr(org_user, _MEMO_ATTR, None)
    if memo is None:
        memo = _empty_mmrs()
        for row in _rows_for(org_user):
            memo[row.game_type] = row.mmr
        setattr(org_user, _MEMO_ATTR, memo)
    return dict(memo)


def get_org_mmr(org_user: OrgUser | None, game_type: int) -> int:
    if org_user is None:
        return 0
    memo: dict[int, int] | None = getattr(org_user, _MEMO_ATTR, None)
    if memo is not None:
        return memo.get(game_type, 0)
    for row in _rows_for(org_user):
        if row.game_type == game_type:
            return row.mmr
    return 0


def org_mmr_map(
    organization_id: int,
    user_ids: Iterable[int],
    game_type: int,
    *,
    fresh: bool = False,
) -> dict[int, int]:
    ids = list(user_ids)
    if not ids:
        return {}
    qs = OrgUserGameMmr.objects.nocache() if fresh else OrgUserGameMmr.objects.all()
    return dict(
        qs.filter(
            org_user__organization_id=organization_id,
            org_user__user_id__in=ids,
            game_type=game_type,
        ).values_list("org_user__user_id", "mmr")
    )


def org_mmr_for(organization_id: int, user_id: int, game_type: int) -> int:
    value = (
        OrgUserGameMmr.objects.filter(
            org_user__organization_id=organization_id,
            org_user__user_id=user_id,
            game_type=game_type,
        )
        .values_list("mmr", flat=True)
        .first()
    )
    return value or 0


def validate_org_mmr(game_type: int, mmr: int | None) -> None:
    if isinstance(game_type, bool) or game_type not in GameType.values:
        raise OrgMmrError(f"Unknown game_type: {game_type!r}")
    if mmr is None:
        return
    if isinstance(mmr, bool) or not isinstance(mmr, int):
        raise OrgMmrError(f"MMR must be an integer, got {mmr!r}")
    lo, hi = MMR_BOUNDS.get(game_type, DEFAULT_MMR_BOUNDS)
    if not lo <= mmr <= hi:
        raise OrgMmrError(f"MMR {mmr} is outside {lo}..{hi}")


def game_mmrs_prefetch(*, fresh: bool) -> Prefetch:
    qs = OrgUserGameMmr.objects.nocache() if fresh else OrgUserGameMmr.objects.all()
    return Prefetch(_PREFETCH_KEY, queryset=qs.select_related("verified_by"))


def _drop_read_caches(org_user: OrgUser) -> None:
    getattr(org_user, "_prefetched_objects_cache", {}).pop(_PREFETCH_KEY, None)
    if hasattr(org_user, _MEMO_ATTR):
        delattr(org_user, _MEMO_ATTR)


def _invalidate_each(objs: Iterable[Model]) -> None:
    for obj in objs:
        try:
            invalidate_obj(obj)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "org_mmr_invalidate_failed",
                system="org",
                subsystem="mmr",
                obj_class=obj.__class__.__name__,
                obj_pk=obj.pk,
                error=str(exc),
            )


def invalidate_org_user_tournaments(org_user: OrgUser) -> None:
    def _do() -> None:
        _invalidate_each(org_user.user.tournaments.all())

    transaction.on_commit(_do)


def mark_dota_mmr_verified(org_user: OrgUser) -> None:
    org_user.has_active_dota_mmr = True
    org_user.dota_mmr_last_verified = timezone.now()
    org_user.save(update_fields=_DOTA_FLAG_FIELDS)


def set_org_mmr(
    org_user: OrgUser,
    game_type: int,
    mmr: int | None,
    *,
    mark_verified: bool,
    verified_by: CustomUser | None = None,
    sync_context: MmrMutationContext | None = None,
) -> OrgUserGameMmr | None:
    validate_org_mmr(game_type, mmr)
    value = mmr or 0
    with transaction.atomic():
        locked = lock_memberships([org_user.pk])[0]
        check_expected_revision(locked, game_type, sync_context)
        existing = (
            OrgUserGameMmr.objects.nocache()
            .filter(org_user_id=org_user.pk, game_type=game_type)
            .first()
        )
        old = existing.mmr if existing is not None else 0
        previous_verified_at = existing.verified_at if existing is not None else None
        now = timezone.now()
        row: OrgUserGameMmr | None = None
        if value:
            if existing is None:
                row = OrgUserGameMmr.objects.create(
                    org_user=org_user,
                    game_type=game_type,
                    mmr=value,
                    verified_at=now if mark_verified else None,
                    verified_by=verified_by if mark_verified else None,
                )
            else:
                existing.mmr = value
                if mark_verified:
                    existing.verified_at = now
                    existing.verified_by = verified_by
                elif value != old:
                    existing.verified_at = None
                    existing.verified_by = None
                existing.save(
                    update_fields=["mmr", "updated_at", "verified_at", "verified_by"]
                )
                row = existing
        elif existing is not None:
            existing.delete()
        if game_type == GameType.DOTA2 and mark_verified:
            mark_dota_mmr_verified(locked)
            org_user.has_active_dota_mmr = locked.has_active_dota_mmr
            org_user.dota_mmr_last_verified = locked.dota_mmr_last_verified
        record_mmr_change(
            locked,
            game_type,
            previous_value=old,
            previous_verified_at=previous_verified_at,
            context=sync_context,
            verification_changed=value == 0
            and mark_verified
            and game_type == GameType.DOTA2,
        )
        _drop_read_caches(org_user)
        log.info(
            "org_mmr_set",
            system="org",
            subsystem="mmr",
            org_user_id=org_user.pk,
            game_type=game_type,
            old_mmr=old,
            new_mmr=value,
            verified=mark_verified,
            verified_by_id=verified_by.pk if verified_by is not None else None,
        )
        if game_type == LEAGUE_GAME and value != old:
            sync_league_mmrs_from_org({org_user.pk: value})
        invalidate_after_commit(org_user)
        invalidate_org_user_tournaments(org_user)
    return row


def mark_org_mmr_verified(
    org_user: OrgUser,
    game_type: int,
    actor: CustomUser | None,
    *,
    sync_context: MmrMutationContext | None = None,
) -> None:
    validate_org_mmr(game_type, None)
    with transaction.atomic():
        locked = lock_memberships([org_user.pk])[0]
        check_expected_revision(locked, game_type, sync_context)
        existing = (
            OrgUserGameMmr.objects.nocache()
            .select_for_update()
            .filter(org_user_id=org_user.pk, game_type=game_type)
            .first()
        )
        previous_value = existing.mmr if existing is not None else 0
        previous_verified_at = (
            existing.verified_at
            if existing is not None
            else locked.dota_mmr_last_verified
            if game_type == GameType.DOTA2
            else None
        )
        if existing is not None:
            existing.verified_at = timezone.now()
            existing.verified_by = actor
            existing.save(update_fields=["verified_at", "verified_by", "updated_at"])
        if game_type == GameType.DOTA2:
            mark_dota_mmr_verified(locked)
            org_user.has_active_dota_mmr = locked.has_active_dota_mmr
            org_user.dota_mmr_last_verified = locked.dota_mmr_last_verified
        record_mmr_change(
            locked,
            game_type,
            previous_value=previous_value,
            previous_verified_at=previous_verified_at,
            context=sync_context,
            verification_changed=existing is None and game_type == GameType.DOTA2,
        )
        _drop_read_caches(org_user)
        log.info(
            "org_mmr_marked_verified",
            system="org",
            subsystem="mmr",
            org_user_id=org_user.pk,
            game_type=game_type,
            row_exists=existing is not None,
            verified_by_id=actor.pk if actor is not None else None,
        )
        invalidate_after_commit(org_user)
        invalidate_org_user_tournaments(org_user)


def clear_dota_mmr_verification(org_user: OrgUser, actor: CustomUser | None) -> None:
    """Withdraw staff verification of the member's Dota MMR; the value stays."""
    with transaction.atomic():
        locked = lock_memberships([org_user.pk])[0]
        existing = (
            OrgUserGameMmr.objects.nocache()
            .select_for_update()
            .filter(org_user_id=org_user.pk, game_type=GameType.DOTA2)
            .first()
        )
        previous_value = existing.mmr if existing is not None else 0
        previous_verified_at = (
            existing.verified_at
            if existing is not None
            else locked.dota_mmr_last_verified
        )
        if existing is not None and existing.verified_at is not None:
            existing.verified_at = None
            existing.verified_by = None
            existing.save(update_fields=["verified_at", "verified_by", "updated_at"])
        locked.has_active_dota_mmr = False
        locked.dota_mmr_last_verified = None
        locked.save(update_fields=_DOTA_FLAG_FIELDS)
        org_user.has_active_dota_mmr = False
        org_user.dota_mmr_last_verified = None
        record_mmr_change(
            locked,
            GameType.DOTA2,
            previous_value=previous_value,
            previous_verified_at=previous_verified_at,
            verification_changed=existing is None,
        )
        _drop_read_caches(org_user)
        log.info(
            "org_mmr_verification_cleared",
            system="org",
            subsystem="mmr",
            org_user_id=org_user.pk,
            actor_id=actor.pk if actor is not None else None,
        )
        invalidate_after_commit(org_user)
        invalidate_org_user_tournaments(org_user)


def _loser_row_wins(loser_row: OrgUserGameMmr, keeper_row: OrgUserGameMmr) -> bool:
    loser_verified = loser_row.verified_at is not None
    keeper_verified = keeper_row.verified_at is not None
    if loser_verified != keeper_verified:
        return loser_verified
    return loser_row.mmr > keeper_row.mmr


@transaction.atomic
def merge_org_mmrs(
    loser: OrgUser, keeper: OrgUser, *, sync_context: MmrMutationContext | None = None
) -> None:
    locked = {member.pk: member for member in lock_memberships([loser.pk, keeper.pk])}
    if len(locked) != 2 or loser.organization_id != keeper.organization_id:
        raise OrgMmrError("Membership unavailable for merge")
    rows = list(
        OrgUserGameMmr.objects.nocache().filter(org_user_id__in=[loser.pk, keeper.pk])
    )
    loser_rows = [row for row in rows if row.org_user_id == loser.pk]
    _drop_read_caches(keeper)
    _drop_read_caches(loser)
    if not loser_rows:
        return
    keeper_rows = {row.game_type: row for row in rows if row.org_user_id == keeper.pk}
    previous = {game: (row.mmr, row.verified_at) for game, row in keeper_rows.items()}
    moved: list[OrgUserGameMmr] = []
    raised: list[OrgUserGameMmr] = []
    now = timezone.now()
    for row in loser_rows:
        target = keeper_rows.get(row.game_type)
        if target is None:
            moved.append(row)
        elif _loser_row_wins(row, target):
            target.mmr = row.mmr
            target.verified_at = row.verified_at
            target.verified_by_id = row.verified_by_id
            target.updated_at = now
            raised.append(target)
    with transaction.atomic():
        if moved:
            OrgUserGameMmr.objects.filter(pk__in=[row.pk for row in moved]).update(
                org_user=keeper, updated_at=now
            )
        if raised:
            OrgUserGameMmr.objects.bulk_update(
                raised, ["mmr", "updated_at", "verified_at", "verified_by"]
            )
        for game in sorted({row.game_type for row in rows}):
            value, verified_at = previous.get(game, (0, None))
            record_mmr_change(
                locked[keeper.pk],
                game,
                previous_value=value,
                previous_verified_at=verified_at,
                context=sync_context,
                identity_changed=True,
            )
        log.info(
            "org_mmr_merged",
            system="org",
            subsystem="mmr",
            loser_org_user_id=loser.pk,
            keeper_org_user_id=keeper.pk,
            moved_games=[row.game_type for row in moved],
            raised_games=[row.game_type for row in raised],
        )
        invalidate_after_commit(loser, keeper)
        transaction.on_commit(lambda: invalidate_model(OrgUserGameMmr))
        invalidate_org_user_tournaments(keeper)


@transaction.atomic
def bulk_set_org_mmrs(
    organization_id: int,
    game_type: int,
    values: dict[int, int | None],
    *,
    sync_context: MmrMutationContext | None = None,
    keep_league_user_ids: Collection[int] = (),
) -> None:
    validate_org_mmr(game_type, None)
    for user_id, value in values.items():
        try:
            validate_org_mmr(game_type, value)
        except OrgMmrError as exc:
            raise OrgMmrError(f"user {user_id}: {exc}") from exc
    org_users = list(
        OrgUser.objects.nocache()
        .select_for_update()
        .filter(organization_id=organization_id, user_id__in=list(values))
        .order_by("pk")
    )
    by_user = {ou.user_id: ou for ou in org_users}
    missing = sorted(set(values) - set(by_user))
    if missing:
        raise OrgMmrError(
            f"users {missing} are not members of organization {organization_id}"
        )
    previous = {
        row.org_user_id: (row.mmr, row.verified_at)
        for row in OrgUserGameMmr.objects.nocache().filter(
            org_user__in=org_users, game_type=game_type
        )
    }
    for member in org_users:
        check_expected_revision(member, game_type, sync_context)
    upserts = [
        OrgUserGameMmr(
            org_user=by_user[uid],
            game_type=game_type,
            mmr=value,
            verified_at=None,
            verified_by=None,
        )
        for uid, value in values.items()
        if value
    ]
    cleared = [by_user[uid].pk for uid, value in values.items() if not value]
    with transaction.atomic():
        if upserts:
            OrgUserGameMmr.objects.bulk_create(
                upserts,
                update_conflicts=True,
                unique_fields=["org_user", "game_type"],
                update_fields=["mmr", "updated_at", "verified_at", "verified_by"],
            )
        if cleared:
            OrgUserGameMmr.objects.filter(
                org_user_id__in=cleared, game_type=game_type
            ).delete()
        for member in org_users:
            old, verified_at = previous.get(member.pk, (0, None))
            record_mmr_change(
                member,
                game_type,
                previous_value=old,
                previous_verified_at=verified_at,
                context=sync_context,
            )
        log.info(
            "org_mmr_set",
            system="org",
            subsystem="mmr",
            organization_id=organization_id,
            game_type=game_type,
            upserted=len(upserts),
            cleared=len(cleared),
        )
        if game_type == LEAGUE_GAME:
            sync_league_mmrs_from_org(
                {by_user[uid].pk: value or 0 for uid, value in values.items()},
                exclude_league_user_ids=keep_league_user_ids,
            )
        user_ids = list(by_user)

        def _do() -> None:
            invalidate_model(OrgUserGameMmr)
            _invalidate_each(org_users)
            _invalidate_each(
                Tournament.objects.filter(users__id__in=user_ids).distinct()
            )

        transaction.on_commit(_do)
