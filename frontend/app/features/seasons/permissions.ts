import type {
  SeasonDetail,
  SeasonStatus,
  SeasonTeamOut,
  SeasonUpdate,
} from './schemas';

export interface SeasonPermissions {
  canManage: boolean;
  canStaff: boolean;
  isCaptain: boolean;
  canRegister: boolean;
  rosterLocked: boolean;
}

/** UI affordances from the server-computed viewer block; the server re-checks every write. */
export function seasonPermissions(
  season: Pick<SeasonDetail, 'viewer'> | null | undefined,
): SeasonPermissions {
  const viewer = season?.viewer;
  return {
    canManage: viewer?.can_manage ?? false,
    canStaff: viewer?.can_staff ?? false,
    isCaptain: viewer?.is_captain ?? false,
    canRegister: viewer?.can_register ?? false,
    rosterLocked: viewer?.roster_locked ?? true,
  };
}

/** Mirrors `ALLOWED` in backend seasons/services/lifecycle.py. */
const TRANSITIONS: Record<SeasonStatus, SeasonStatus[]> = {
  draft: ['registration_open'],
  registration_open: ['registration_closed', 'cancelled'],
  registration_closed: ['registration_open', 'regular_season', 'cancelled'],
  regular_season: ['playoffs', 'completed', 'cancelled'],
  playoffs: ['completed', 'cancelled'],
  completed: [],
  cancelled: [],
};

/**
 * The next statuses an admin can move a season to. With `playoffSize`, a
 * regular season offers playoffs or completed, whichever the size allows.
 */
export function allowedTransitions(
  status: SeasonStatus,
  playoffSize?: number,
): SeasonStatus[] {
  const next = TRANSITIONS[status];
  if (status !== 'regular_season' || playoffSize === undefined) return next;
  return next.filter((to) =>
    to === 'playoffs'
      ? playoffSize > 0
      : to === 'completed'
        ? playoffSize === 0
        : true,
  );
}

/** Editable at any status (`ALWAYS_EDITABLE` on the server). */
export const ALWAYS_EDITABLE_FIELDS = [
  'name',
  'description',
  'registration_opens_at',
  'registration_closes_at',
  'roster_lock_at',
  'season_starts_at',
] as const satisfies readonly (keyof SeasonUpdate)[];

export const SEASON_CONFIG_FIELDS = [
  'roster_min',
  'roster_max',
  'team_mmr_total_cap',
  'player_mmr_cap',
  'format',
  'swiss_rounds',
  'match_best_of',
  'points_model',
  'tiebreakers',
  'match_weekday',
  'match_time',
  'timezone',
  'reschedule_window_days',
  'playoff_size',
  'playoff_best_of',
] as const satisfies readonly (keyof SeasonUpdate)[];

const PLAYOFF_LOWERING_STATUSES: readonly SeasonStatus[] = [
  'registration_closed',
  'regular_season',
];

/** True when `playoff_size` may only be lowered (every other config field is frozen). */
export function playoffSizeLowerOnly(status: SeasonStatus): boolean {
  return PLAYOFF_LOWERING_STATUSES.includes(status);
}

/**
 * Config fields the server's freeze rules refuse to change for this season.
 * `team_count` counts approved teams, which lock the format during registration.
 */
export function lockedFields(
  season: Pick<SeasonDetail, 'status' | 'team_count'>,
): Set<keyof SeasonUpdate> {
  switch (season.status) {
    case 'draft':
      return new Set();
    case 'registration_open':
      return new Set(season.team_count > 0 ? ['format'] : []);
    default:
      return new Set(
        SEASON_CONFIG_FIELDS.filter(
          (f) => !(f === 'playoff_size' && playoffSizeLowerOnly(season.status)),
        ),
      );
  }
}

/** Why a locked field cannot change, shown under it. */
export function lockedFieldHint(
  season: Pick<SeasonDetail, 'status'>,
  field: keyof SeasonUpdate,
): string {
  if (season.status === 'registration_open' && field === 'format')
    return 'Locked once a team has been approved.';
  if (playoffSizeLowerOnly(season.status))
    return 'Fixed once registration closes; only the playoff size can be lowered.';
  return 'Fixed at this stage of the season.';
}

/** Whether the roster picker may query `eligible-users` (it 403s for everyone else). */
export function canPickMembers(
  viewer: Pick<
    SeasonDetail['viewer'],
    'can_register' | 'is_captain' | 'roster_locked' | 'can_manage'
  >,
): boolean {
  return (
    viewer.can_register ||
    (viewer.is_captain && !viewer.roster_locked) ||
    viewer.can_manage
  );
}

/** Statuses before the regular season, while members may still leave on their own. */
const LEAVABLE_STATUSES: readonly SeasonStatus[] = [
  'draft',
  'registration_open',
  'registration_closed',
];

const ACTIVE_TEAM_STATUSES: readonly SeasonTeamOut['status'][] = [
  'pending',
  'approved',
];

/** A non-captain member may leave an active team until the regular season starts. */
export function canLeaveTeam(
  season: Pick<SeasonDetail, 'status'>,
  team: Pick<SeasonTeamOut, 'status' | 'captain'>,
  viewerPk: number | null,
): boolean {
  return (
    viewerPk !== null &&
    team.captain?.pk !== viewerPk &&
    ACTIVE_TEAM_STATUSES.includes(team.status) &&
    LEAVABLE_STATUSES.includes(season.status)
  );
}

/** Captains withdraw their own team only while the roster is unlocked. */
export function canWithdrawTeam(
  viewer: Pick<SeasonDetail['viewer'], 'is_captain' | 'roster_locked'>,
  team: Pick<SeasonTeamOut, 'status'>,
): boolean {
  return (
    viewer.is_captain &&
    !viewer.roster_locked &&
    ACTIVE_TEAM_STATUSES.includes(team.status)
  );
}
