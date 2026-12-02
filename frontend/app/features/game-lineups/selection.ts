import type { BracketMatch } from '~/components/bracket/types';
import type { TeamType } from '~/components/tournament/types';
import { withPeople, type TeamState } from '~/features/team-states/schemas';
import type {
  GameLineupSummary,
  LineupKind,
  LineupRevision,
  LineupRevisionDetail,
  LineupSide,
} from './schemas';

export const LINEUP_REVISION_PARAM = 'lineup_revision';

type Slot = 'radiant' | 'dire';

export type LineupStatusKey =
  | 'locked'
  | 'preview'
  | 'awaiting_teams'
  | 'unknown'
  | 'bye';

export function lineupStatus(
  summary: GameLineupSummary | undefined | null,
  hasBothTeams: boolean,
): { key: LineupStatusKey; label: string } {
  switch (summary?.status) {
    case 'locked':
      return {
        key: 'locked',
        label: summary.available
          ? `Locked lineup v${summary.version}`
          : 'Locked lineup (not public)',
      };
    case 'unknown_pre_rollout':
      return {
        key: 'unknown',
        label: 'Lineup not recorded (played before lineup history)',
      };
    case 'no_complete_lineup':
      return { key: 'bye', label: 'Bye: no complete lineup to record' };
    default:
      return hasBothTeams
        ? { key: 'preview', label: 'Live preview: lineup not locked yet' }
        : { key: 'awaiting_teams', label: 'Awaiting teams' };
  }
}

export const UNKNOWN_LINEUP_BADGE = 'Current teams';
export const UNKNOWN_LINEUP_HINT = 'Teams shown are current, not as played.';

export const LINEUP_KIND_LABELS: Record<LineupKind, string> = {
  explicit_lock: 'Locked by staff',
  lobby_lock: 'Locked by lobby',
  automatic_start: 'Locked at game start',
  unplayed_result: 'Locked at result',
  correction: 'Correction',
  bracket_save: 'Bracket save',
};

export type SideDisplay =
  | { mode: 'empty' }
  | { mode: 'live'; team: TeamType }
  | {
      mode: 'pinned';
      side: LineupSide;
      /** Today's person record, only when it is the recorded captain. */
      captain: TeamType['captain'] | null;
      live: TeamType | undefined;
    };

/** Recorded side for display; a live team that differs (an unsaved edit) wins. */
export function bracketSideDisplay(
  match: Pick<BracketMatch, 'radiantTeam' | 'direTeam' | 'lineup'>,
  slot: Slot,
): SideDisplay {
  const live = slot === 'radiant' ? match.radiantTeam : match.direTeam;
  const side = match.lineup?.available ? match.lineup[slot] : null;
  if (side && (!live || live.pk === side.team_identity_id)) {
    const liveCaptain = live?.captain ?? null;
    return {
      mode: 'pinned',
      side,
      captain:
        liveCaptain && liveCaptain.pk === side.captain_id ? liveCaptain : null,
      live,
    };
  }
  return live ? { mode: 'live', team: live } : { mode: 'empty' };
}

/** Winner for display: the live derivation, else the recorded side. */
export function displayWinner(
  match: Pick<BracketMatch, 'winner' | 'lineup'>,
): Slot | undefined {
  return match.winner ?? match.lineup?.winner_side ?? undefined;
}

export function withoutLineupRevision(params: URLSearchParams): string {
  const next = new URLSearchParams(params);
  next.delete(LINEUP_REVISION_PARAM);
  const query = next.toString();
  return query ? `?${query}` : '';
}

/** The revision a game view resolves: an explicit selection, else the readable active one. */
export function lineupRevisionTarget(
  summary: GameLineupSummary | undefined | null,
  selectedRevisionId: string | null,
): string | null {
  if (selectedRevisionId) return selectedRevisionId;
  return summary?.available ? summary.active_revision_id : null;
}

export type LineupView =
  | { mode: 'live' }
  | { mode: 'loading' }
  | { mode: 'unavailable' }
  | {
      mode: 'pinned';
      revision: LineupRevision;
      isActive: boolean;
      radiant: TeamState | null;
      dire: TeamState | null;
      winnerSide: Slot | null;
    };

export function resolveLineupView(input: {
  gameId: number | undefined;
  summary: GameLineupSummary | undefined | null;
  selectedRevisionId: string | null;
  winningTeamId: number | null | undefined;
  detail: LineupRevisionDetail | null | undefined;
  isLoading: boolean;
  isError?: boolean;
}): LineupView {
  const { summary, selectedRevisionId, detail } = input;
  const target = lineupRevisionTarget(summary, selectedRevisionId);
  if (target == null) {
    return summary?.status === 'locked'
      ? { mode: 'unavailable' }
      : { mode: 'live' };
  }
  if (input.isError || detail === null) return { mode: 'unavailable' };
  if (
    input.isLoading ||
    !detail ||
    detail.revision.id !== target ||
    detail.game_id !== input.gameId
  ) {
    return { mode: 'loading' };
  }
  const revision = detail.revision;
  const state = (id: string | null): TeamState | null => {
    const envelope = id ? detail.states[id] : undefined;
    return envelope ? withPeople(envelope, detail.people) : null;
  };
  const isActive = revision.id === summary?.active_revision_id;
  let winnerSide: Slot | null = null;
  if (isActive) {
    winnerSide = summary?.winner_side ?? null;
  } else if (input.winningTeamId != null) {
    if (input.winningTeamId === revision.radiant_team_identity_id)
      winnerSide = 'radiant';
    if (input.winningTeamId === revision.dire_team_identity_id)
      winnerSide = 'dire';
  }
  return {
    mode: 'pinned',
    revision,
    isActive,
    radiant: state(revision.radiant_state_id),
    dire: state(revision.dire_state_id),
    winnerSide,
  };
}
