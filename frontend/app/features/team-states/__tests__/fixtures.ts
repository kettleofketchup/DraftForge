import type { TeamState } from '../schemas';

export const STATE_ID = '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2b01';
export const NEXT_STATE_ID = '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2b02';

export const stateBody = {
  id: STATE_ID,
  team_identity_id: 1,
  revision: 7,
  schema_version: 1,
  recorded_at: '2026-11-27T18:04:00Z',
  origin: 'mutation',
  view_mode: 'pinned',
  payload: {
    name: 'Team North',
    captain_id: 2,
    deputy_captain_id: 3,
    member_ids: [2, 3, 4, 13],
    dropin_ids: [12],
    left_ids: [5],
    league_user_ids: [40],
    draft_order: 1,
    points: 0,
    placement: null,
    rating_context: { organization_id: 7, game_type: 1, league_id: 3 },
    draft_mmr_by_user_id: { '2': 4000, '3': 3500, '4': 3000, '13': 2000 },
    total_draft_mmr: 12500,
  },
  people: {
    '2': {
      pk: 2,
      available: true,
      username: 'north_captain',
      nickname: null,
      avatar: null,
      discordId: null,
      discordNickname: null,
      avatarUrl: null,
    },
    '3': {
      pk: 3,
      available: true,
      username: 'north_deputy',
      nickname: null,
      avatar: null,
      discordId: null,
      discordNickname: null,
      avatarUrl: null,
    },
    '4': {
      pk: 4,
      available: true,
      username: 'north_member',
      nickname: 'Member Four',
      avatar: null,
      discordId: null,
      discordNickname: null,
      avatarUrl: null,
    },
    '5': {
      pk: 5,
      available: true,
      username: 'north_dropout',
      nickname: null,
      avatar: null,
      discordId: null,
      discordNickname: null,
      avatarUrl: null,
    },
    '12': {
      pk: 12,
      available: true,
      username: 'north_standin',
      nickname: null,
      avatar: null,
      discordId: null,
      discordNickname: null,
      avatarUrl: null,
    },
    '13': { pk: 13, available: false },
  },
};

export const pinnedState = stateBody as unknown as TeamState;

export function stateWith(
  changes: Partial<TeamState['payload']>,
  meta: Partial<Omit<TeamState, 'payload'>> = {},
): TeamState {
  return {
    ...pinnedState,
    ...meta,
    payload: { ...pinnedState.payload, ...changes },
  };
}
