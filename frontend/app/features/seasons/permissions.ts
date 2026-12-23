import type { SeasonDetail } from './schemas';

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
