import { DisplayName } from '~/components/user/avatar';
import type { DraftTeam } from './types';

type Captain = DraftTeam['captain'];

/**
 * The captain to display for a draft side. A pinned side shows its recorded
 * captain (current name and avatar), never today's captain; `captain` itself
 * stays live for turn and permission checks.
 */
export function displayCaptain(team: DraftTeam | null | undefined): Captain {
  if (!team) return null;
  if (team.team_state_id == null) return team.captain;
  const pinned = team.pinned_captain_id;
  if (pinned == null) return null;
  if (team.captain?.pk === pinned) return team.captain;
  return team.members.find((m) => m.pk === pinned) ?? null;
}

export function draftTeamLabel(team: DraftTeam | null | undefined): string {
  if (!team) return '';
  const captain = displayCaptain(team);
  return captain ? DisplayName(captain) : team.team_name;
}
