import type { BracketMatch } from '~/components/bracket/types';
import type { TeamType } from '~/components/tournament/types';
import { stateBody } from '~/features/team-states/__tests__/fixtures';
import { GameLineupSummarySchema, type GameLineupSummary } from '../schemas';

export const GAME = 41;
export const TOURNAMENT = 5;

export const revId = (n: number) => `0b6d0d55-1c1e-4d1e-8f43-00000000000${n}`;
export const stateId = (n: number) => `6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2c0${n}`;

function envelope(id: string, teamId: number, name: string, captain: number) {
  const { people: _people, ...rest } = stateBody;
  return {
    ...rest,
    id,
    team_identity_id: teamId,
    payload: {
      ...stateBody.payload,
      name,
      captain_id: captain,
      deputy_captain_id: null,
      member_ids: [captain],
      dropin_ids: [],
      left_ids: [],
      draft_mmr_by_user_id: { [String(captain)]: 4000 },
      total_draft_mmr: 4000,
    },
  };
}

export const person = (pk: number, username: string) => ({
  pk,
  available: true,
  username,
  nickname: null,
  avatar: null,
  discordId: null,
  discordNickname: null,
  avatarUrl: null,
});

/** v1: North vs South at lock; v2 re-records North (new name and captain) and keeps South's v1 state. */
export const states = {
  [stateId(1)]: envelope(stateId(1), 1, 'North at lock', 2),
  [stateId(2)]: envelope(stateId(2), 2, 'South at lock', 6),
  [stateId(3)]: envelope(stateId(3), 1, 'North corrected', 3),
};
export const people = {
  '2': person(2, 'north_captain'),
  '3': person(3, 'north_new_captain'),
  '6': person(6, 'south_captain'),
};

export function revision(
  version: number,
  overrides: Record<string, unknown> = {},
) {
  return {
    id: revId(version),
    game_id: GAME,
    version,
    kind: version === 1 ? 'explicit_lock' : 'correction',
    recorded_at: `2026-11-2${version}T18:04:00.123456Z`,
    scope: { organization_id: 7, league_id: 3, tournament_id: TOURNAMENT },
    previous_revision_id: version > 1 ? revId(version - 1) : null,
    previous_revision_unavailable: false,
    radiant_team_identity_id: 1,
    dire_team_identity_id: 2,
    radiant_state_id: version === 1 ? stateId(1) : stateId(3),
    dire_state_id: stateId(2),
    ...overrides,
  };
}

export function historyPage(
  revisions: ReturnType<typeof revision>[],
  overrides: Record<string, unknown> = {},
) {
  return {
    game_id: GAME,
    revisions,
    states,
    people,
    active_revision_id: revId(2),
    active_version: 2,
    next_cursor: null,
    ...overrides,
  };
}

export function revisionDetail(version: number) {
  return {
    game_id: GAME,
    revision: revision(version),
    states,
    people,
    active_revision_id: revId(2),
    active_version: 2,
  };
}

export function summary(
  overrides: Record<string, unknown> = {},
): GameLineupSummary {
  return GameLineupSummarySchema.parse({
    status: 'locked',
    version: 2,
    active_revision_id: revId(2),
    kind: 'correction',
    recorded_at: '2026-11-22T18:04:00Z',
    available: true,
    radiant: {
      state_id: stateId(3),
      team_identity_id: 1,
      name: 'North corrected',
      captain_id: 3,
    },
    dire: {
      state_id: stateId(2),
      team_identity_id: 2,
      name: 'South at lock',
      captain_id: 6,
    },
    winner_side: null,
    ...overrides,
  });
}

export const liveNorth = {
  pk: 1,
  name: 'North renamed today',
  captain: { pk: 9, username: 'north_today' },
} as unknown as TeamType;
export const liveSouth = {
  pk: 2,
  name: 'South today',
  captain: { pk: 6, username: 'south_captain' },
} as unknown as TeamType;

export function bracketMatch(
  overrides: Partial<BracketMatch> = {},
): BracketMatch {
  return {
    id: 'w-1-0',
    gameId: GAME,
    round: 1,
    position: 0,
    bracketType: 'winners',
    eliminationType: 'double',
    radiantTeam: liveNorth,
    direTeam: liveSouth,
    status: 'pending',
    lineup: summary(),
    liveTeamIds: { radiant: 1, dire: 2, winning: null },
    ...overrides,
  };
}
