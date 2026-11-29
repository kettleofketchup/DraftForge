import type { Edge, Node } from '@xyflow/react';
import { create } from 'zustand';
import type { BracketMatchDTO as ApiBracketMatch } from '~/components/bracket/schemas';
import type { BracketMatch, SeedingMethod } from '~/components/bracket/types';
import {
  generateBracket,
  reseedBracket,
} from '~/components/bracket/utils/bracketFactory';
import type { TeamType } from '~/components/tournament/types.d';
import { getLogger } from '~/lib/logger';

const log = getLogger('bracket:store');

/**
 * Generate a consistent string ID for bracket matches
 * Format: {bracketType}-{round}-{position} e.g., "winners-1-0"
 */
export function generateMatchId(
  bracketType: string,
  round: number,
  position: number,
): string {
  // Use short prefixes for cleaner IDs
  const typePrefix: Record<string, string> = {
    winners: 'w',
    losers: 'l',
    grand_finals: 'gf',
    swiss: 'sw',
  };

  return `${typePrefix[bracketType] || bracketType}-${round}-${position}`;
}

/**
 * Converts API response match (snake_case) to frontend match (camelCase)
 */
export function mapApiMatchToMatch(
  apiMatch: ApiBracketMatch,
  allMatches: ApiBracketMatch[],
): BracketMatch {
  const id = generateMatchId(
    apiMatch.bracket_type,
    apiMatch.round,
    apiMatch.position,
  );

  // Determine winner by comparing winning_team with radiant/dire teams
  let winner: 'radiant' | 'dire' | undefined;
  if (apiMatch.winning_team && apiMatch.radiant_team && apiMatch.dire_team) {
    if (apiMatch.winning_team.pk === apiMatch.radiant_team.pk) {
      winner = 'radiant';
    } else if (apiMatch.winning_team.pk === apiMatch.dire_team.pk) {
      winner = 'dire';
    }
  }

  // Find the next match by pk and generate its string ID
  let nextMatchId: string | undefined;
  if (apiMatch.next_game) {
    const nextMatch = allMatches.find((m) => m.pk === apiMatch.next_game);
    if (nextMatch) {
      nextMatchId = generateMatchId(
        nextMatch.bracket_type,
        nextMatch.round,
        nextMatch.position,
      );
    }
  }

  // Find the loser's next match
  let loserNextMatchId: string | undefined;
  if (apiMatch.loser_next_game) {
    const loserNextMatch = allMatches.find(
      (m) => m.pk === apiMatch.loser_next_game,
    );
    if (loserNextMatch) {
      loserNextMatchId = generateMatchId(
        loserNextMatch.bracket_type,
        loserNextMatch.round,
        loserNextMatch.position,
      );
    }
  }

  return {
    id,
    gameId: apiMatch.pk,
    round: apiMatch.round,
    position: apiMatch.position,
    bracketType: apiMatch.bracket_type,
    eliminationType: apiMatch.elimination_type || 'double',
    radiantTeam: apiMatch.radiant_team,
    direTeam: apiMatch.dire_team,
    winner,
    status: apiMatch.status,
    steamMatchId: apiMatch.gameid ?? undefined,
    herodraft_id: apiMatch.herodraft_id ?? undefined,
    lobbyState: apiMatch.lobby_state ?? undefined,
    nextMatchId,
    nextMatchSlot: apiMatch.next_game_slot ?? undefined,
    loserNextMatchId,
    loserNextMatchSlot: apiMatch.loser_next_game_slot ?? undefined,
    swissRecordWins: apiMatch.swiss_record_wins,
    swissRecordLosses: apiMatch.swiss_record_losses,
    lineup: apiMatch.lineup,
    liveTeamIds: apiMatch.live_team_ids,
  };
}

function placeTeam(
  matches: BracketMatch[],
  matchId: string,
  slot: 'radiant' | 'dire',
  team: TeamType,
): BracketMatch[] {
  return matches.map((m) =>
    m.id === matchId
      ? { ...m, [slot === 'radiant' ? 'radiantTeam' : 'direTeam']: team }
      : m,
  );
}

interface BracketStore {
  // State
  tournamentId: number | null;
  matches: BracketMatch[];
  nodes: Node[];
  edges: Edge[];
  isDirty: boolean;
  isVirtual: boolean;
  /** Unsaved edits that only a full Save can persist (teams, seeding, held results). */
  hasStructuralEdits: boolean;
  /** Match results sent to advance-winner that haven't settled yet. */
  pendingResultWrites: number;
  /** Server bracket version the local copy was loaded from; sent with Save. */
  baseVersion: string | null;

  // Actions
  bindTournament: (tournamentId: number | null) => void;
  setMatches: (matches: BracketMatch[]) => void;
  setNodes: (nodes: Node[]) => void;
  setEdges: (edges: Edge[]) => void;

  // Bracket operations
  generateBracket: (teams: TeamType[], method: SeedingMethod) => void;
  reseedBracket: (teams: TeamType[], method: SeedingMethod) => void;
  assignTeamToSlot: (
    matchId: string,
    slot: 'radiant' | 'dire',
    team: TeamType,
  ) => void;
  removeTeamFromSlot: (matchId: string, slot: 'radiant' | 'dire') => void;
  setMatchWinner: (matchId: string, winner: 'radiant' | 'dire') => void;
  advanceWinner: (matchId: string) => void;
  unsetMatchWinner: (matchId: string) => void;
  holdResultForSave: () => void;
  beginResultWrite: () => void;
  endResultWrite: () => number;

  // Persistence
  resetBracket: () => void;
}

export const useBracketStore = create<BracketStore>()((set, get) => ({
  tournamentId: null,
  matches: [],
  nodes: [],
  edges: [],
  isDirty: false,
  isVirtual: true,
  hasStructuralEdits: false,
  pendingResultWrites: 0,
  baseVersion: null,

  bindTournament: (tournamentId) => {
    const previous = get();
    if (previous.tournamentId === tournamentId) return;
    if (previous.isDirty && previous.tournamentId !== null) {
      log.warn('bracket_unsaved_edits_dropped', {
        from: previous.tournamentId,
        to: tournamentId,
      });
    }
    set({
      tournamentId,
      matches: [],
      nodes: [],
      edges: [],
      isDirty: false,
      isVirtual: true,
      hasStructuralEdits: false,
      pendingResultWrites: 0,
      baseVersion: null,
    });
  },

  setMatches: (matches) =>
    set({ matches, isDirty: true, hasStructuralEdits: true }),
  setNodes: (nodes) => set({ nodes }),
  setEdges: (edges) => set({ edges }),

  generateBracket: (teams, method) => {
    log.debug('Generating bracket', { teams: teams.length, method });
    const result = generateBracket('double_elimination', teams, method);
    set({
      matches: result.matches,
      isDirty: true,
      hasStructuralEdits: true,
      isVirtual: true,
    });
  },

  reseedBracket: (teams, method) => {
    log.debug('Reseeding bracket', { method });
    const reseeded = reseedBracket(get().matches, teams, method);
    set({
      matches: reseeded,
      isDirty: true,
      hasStructuralEdits: true,
    });
  },

  assignTeamToSlot: (matchId, slot, team) => {
    log.debug('Assigning team to slot', { matchId, slot, team: team.name });
    set((state) => ({
      matches: placeTeam(state.matches, matchId, slot, team),
      isDirty: true,
      hasStructuralEdits: true,
    }));
  },

  removeTeamFromSlot: (matchId, slot) => {
    log.debug('Removing team from slot', { matchId, slot });
    set((state) => ({
      matches: state.matches.map((m) =>
        m.id === matchId
          ? {
              ...m,
              [slot === 'radiant' ? 'radiantTeam' : 'direTeam']: undefined,
            }
          : m,
      ),
      isDirty: true,
      hasStructuralEdits: true,
    }));
  },

  setMatchWinner: (matchId, winner) => {
    log.debug('Setting match winner', { matchId, winner });
    set((state) => ({
      matches: state.matches.map((m) =>
        m.id === matchId ? { ...m, winner, status: 'completed' as const } : m,
      ),
      isDirty: true,
    }));
  },

  advanceWinner: (matchId) => {
    const match = get().matches.find((m) => m.id === matchId);
    if (!match?.winner) return;

    const winningTeam =
      match.winner === 'radiant' ? match.radiantTeam : match.direTeam;
    const losingTeam =
      match.winner === 'radiant' ? match.direTeam : match.radiantTeam;

    // Advance winner to next match
    if (winningTeam && match.nextMatchId && match.nextMatchSlot) {
      const target = get().matches.find((m) => m.id === match.nextMatchId);
      if (target) {
        log.info('bracket_advance_winner', {
          matchId,
          bracketType: match.bracketType,
          nextMatchId: match.nextMatchId,
          slot: match.nextMatchSlot,
          team: winningTeam.name,
        });
        const targetId = match.nextMatchId;
        const targetSlot = match.nextMatchSlot;
        set((state) => ({
          matches: placeTeam(state.matches, targetId, targetSlot, winningTeam),
        }));
      } else {
        log.warn('bracket_advance_winner_target_missing', {
          matchId,
          nextMatchId: match.nextMatchId,
        });
      }
    } else if (winningTeam && match.bracketType !== 'grand_finals') {
      log.warn('bracket_advance_winner_no_next', {
        matchId,
        bracketType: match.bracketType,
        round: match.round,
        hasNextId: !!match.nextMatchId,
        hasNextSlot: !!match.nextMatchSlot,
      });
    }

    // Advance loser to losers bracket (double elimination)
    if (losingTeam && match.loserNextMatchId && match.loserNextMatchSlot) {
      const target = get().matches.find((m) => m.id === match.loserNextMatchId);
      if (target) {
        log.info('bracket_advance_loser', {
          matchId,
          bracketType: match.bracketType,
          loserNextMatchId: match.loserNextMatchId,
          slot: match.loserNextMatchSlot,
          team: losingTeam.name,
        });
        const targetId = match.loserNextMatchId;
        const targetSlot = match.loserNextMatchSlot;
        set((state) => ({
          matches: placeTeam(state.matches, targetId, targetSlot, losingTeam),
        }));
      } else {
        log.warn('bracket_advance_loser_target_missing', {
          matchId,
          loserNextMatchId: match.loserNextMatchId,
        });
      }
    } else if (
      losingTeam &&
      match.eliminationType === 'double' &&
      match.bracketType === 'winners'
    ) {
      // Losing in WB with no loserNext wired = eliminated from a bracket that
      // was supposed to drop to losers. Almost always a wiring bug, not the
      // intended terminal placement, so log loudly.
      log.warn('bracket_advance_loser_no_target', {
        matchId,
        bracketType: match.bracketType,
        round: match.round,
        hasLoserNextId: !!match.loserNextMatchId,
        hasLoserNextSlot: !!match.loserNextMatchSlot,
      });
    }
  },

  unsetMatchWinner: (matchId) => {
    const match = get().matches.find((m) => m.id === matchId);
    if (!match) return;

    // Recovery case: the row is in status=completed but no winner can be
    // derived (the backend's winning_team FK no longer matches either
    // current team — e.g. teams changed after the winner was set).
    // We don't know which downstream slots to clear, so just reset this
    // row's status; admin can re-enter the winner from a clean state.
    if (!match.winner) {
      if (match.status !== 'completed') return;
      log.debug('Unsetting match status (no derivable winner)', { matchId });
      set((state) => ({
        matches: state.matches.map((m) =>
          m.id === matchId ? { ...m, status: 'pending' as const } : m,
        ),
        isDirty: true,
      }));
      return;
    }

    const winningTeam =
      match.winner === 'radiant' ? match.radiantTeam : match.direTeam;
    const losingTeam =
      match.winner === 'radiant' ? match.direTeam : match.radiantTeam;

    log.debug('Unsetting match winner', {
      matchId,
      previousWinner: match.winner,
    });

    set((state) => ({
      matches: state.matches.map((m) => {
        if (m.id === matchId) {
          return { ...m, winner: undefined, status: 'pending' as const };
        }
        // Clear winning team from next match slot
        if (match.nextMatchId && m.id === match.nextMatchId) {
          const slot = match.nextMatchSlot;
          if (slot === 'radiant' && m.radiantTeam?.pk === winningTeam?.pk) {
            return { ...m, radiantTeam: undefined };
          }
          if (slot === 'dire' && m.direTeam?.pk === winningTeam?.pk) {
            return { ...m, direTeam: undefined };
          }
        }
        // Clear losing team from losers bracket slot
        if (match.loserNextMatchId && m.id === match.loserNextMatchId) {
          const slot = match.loserNextMatchSlot;
          if (slot === 'radiant' && m.radiantTeam?.pk === losingTeam?.pk) {
            return { ...m, radiantTeam: undefined };
          }
          if (slot === 'dire' && m.direTeam?.pk === losingTeam?.pk) {
            return { ...m, direTeam: undefined };
          }
        }
        return m;
      }),
      isDirty: true,
    }));
  },

  holdResultForSave: () => set({ isDirty: true, hasStructuralEdits: true }),

  beginResultWrite: () =>
    set((state) => ({
      pendingResultWrites: state.pendingResultWrites + 1,
      isDirty: true,
    })),

  endResultWrite: () => {
    const remaining = Math.max(0, get().pendingResultWrites - 1);
    set({ pendingResultWrites: remaining });
    return remaining;
  },

  resetBracket: () => {
    log.debug('Resetting bracket');
    set({
      matches: [],
      nodes: [],
      edges: [],
      isDirty: true, // Prevents useBracketQuery from re-seeding until user saves or generates
      hasStructuralEdits: true,
      isVirtual: true,
    });
  },
}));

/** True unless the store holds a different tournament's bracket. */
export function isBracketStoreFor(tournamentId: number | null | undefined) {
  const bound = useBracketStore.getState().tournamentId;
  return bound === null || bound === tournamentId;
}
