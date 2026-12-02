import type { UserType } from '~/components/user/types';
import type { LeagueMatchType } from './schemas';

type Slot = 'radiant' | 'dire';

export type LeagueSideDisplay =
  | { mode: 'person'; user: UserType; teamName: string | null }
  | { mode: 'team'; teamName: string }
  | { mode: 'bye' }
  | { mode: 'unavailable' }
  | { mode: 'tbd' };

/**
 * A pinned game shows its recorded side: today's person record only when it
 * is the recorded captain, else the recorded team name. Unpinned games stay live.
 */
export function leagueSideDisplay(
  match: LeagueMatchType,
  slot: Slot,
): LeagueSideDisplay {
  const liveCaptain =
    (slot === 'radiant' ? match.radiant_captain : match.dire_captain) ?? null;
  const liveName =
    slot === 'radiant' ? match.radiant_team_name : match.dire_team_name;
  const lineup = match.lineup;
  const side = lineup?.available ? lineup[slot] : null;
  if (side) {
    if (liveCaptain?.pk != null && liveCaptain.pk === side.captain_id) {
      return { mode: 'person', user: liveCaptain, teamName: side.name };
    }
    return { mode: 'team', teamName: side.name };
  }
  if (lineup?.status === 'locked') return { mode: 'unavailable' };
  if (liveCaptain) {
    return { mode: 'person', user: liveCaptain, teamName: liveName };
  }
  if (liveName) return { mode: 'team', teamName: liveName };
  return lineup?.status === 'no_complete_lineup'
    ? { mode: 'bye' }
    : { mode: 'tbd' };
}

/** The winning side: the recorded one for a pinned game, else the live teams. */
export function leagueWinner(match: LeagueMatchType): Slot | null {
  if (match.lineup?.available && match.lineup.winner_side) {
    return match.lineup.winner_side;
  }
  if (match.winning_team == null) return null;
  if (match.winning_team === match.radiant_team) return 'radiant';
  if (match.winning_team === match.dire_team) return 'dire';
  return null;
}
