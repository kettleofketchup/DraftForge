import { stateBody } from '~/features/team-states/__tests__/fixtures';
import type {
  DetailCheckpoint,
  DraftCheckpoint,
  DraftCheckpointDetail,
  DraftHistoryPage,
  PageCheckpoint,
} from '../schemas';
import { resolveDisplayContext, type PinnedContext } from '../selection';

export const RUN_ID = '0b5d7a52-1111-4c3e-9a65-000000000001';
export const OLD_RUN_ID = '0b5d7a52-1111-4c3e-9a65-000000000002';
export const NORTH_STATE = '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2b01';
export const SOUTH_STATE = '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2b03';

export const cpId = (n: number): string =>
  `9a0e0000-0000-4000-8000-${String(n).padStart(12, '0')}`;

const person = (pk: number, username: string) => ({
  pk,
  available: true as const,
  username,
  nickname: null,
  avatar: null,
  discordId: null,
  discordNickname: null,
  avatarUrl: null,
});

export const northEnvelope = (() => {
  const { people: _people, ...envelope } = stateBody;
  return envelope;
})();

export const southEnvelope = {
  ...northEnvelope,
  id: SOUTH_STATE,
  team_identity_id: 2,
  revision: 3,
  payload: {
    ...northEnvelope.payload,
    name: 'Team South',
    captain_id: 20,
    deputy_captain_id: null,
    member_ids: [20, 21],
    dropin_ids: [],
    left_ids: [],
    league_user_ids: [],
    draft_order: 2,
    draft_mmr_by_user_id: { '20': 3000, '21': 2500 },
    total_draft_mmr: 5500,
  },
};

export const people = {
  ...stateBody.people,
  '20': person(20, 'south_captain'),
  '21': person(21, 'south_member'),
  '30': person(30, 'free_agent'),
};

export const roundFacts = [
  {
    round_id: 101,
    pick_number: 1,
    pick_phase: 1,
    team_id: 1,
    captain_id: 2,
    choice_id: 13,
    was_tie: false,
    tie_roll_data: null,
    history_availability: 'captured',
    committed_checkpoint_id: cpId(1),
  },
  {
    round_id: 102,
    pick_number: 2,
    pick_phase: 1,
    team_id: 2,
    captain_id: 20,
    choice_id: 21,
    was_tie: false,
    tie_roll_data: null,
    history_availability: 'captured',
    committed_checkpoint_id: cpId(2),
  },
  {
    round_id: 103,
    pick_number: 3,
    pick_phase: 2,
    team_id: 2,
    captain_id: 20,
    choice_id: null,
    was_tie: false,
    tie_roll_data: null,
    history_availability: 'not_picked',
    committed_checkpoint_id: null,
  },
  {
    round_id: 104,
    pick_number: 4,
    pick_phase: 2,
    team_id: 1,
    captain_id: 2,
    choice_id: null,
    was_tie: false,
    tie_roll_data: null,
    history_availability: 'not_picked',
    committed_checkpoint_id: null,
  },
] as const;

export const recordedPool = (
  basis: 'before_pick' | 'at_checkpoint' = 'before_pick',
  players = [
    { user_id: 21, draft_mmr: 2500 },
    { user_id: 30, draft_mmr: 1800 },
  ],
): Extract<DetailCheckpoint['available_pool'], { status: 'recorded' }> => ({
  status: 'recorded',
  basis,
  rating_context: { organization_id: 1, league_id: 1, game_type: 1 },
  players,
});

export function checkpoint(
  sequence: number,
  changes: Partial<DetailCheckpoint> = {},
): DetailCheckpoint {
  const kind = changes.kind ?? 'pick_committed';
  return {
    id: cpId(sequence),
    run_id: RUN_ID,
    sequence,
    kind,
    recorded_at: '2026-11-27T18:04:00Z',
    round_id: 102,
    pick_number: 2,
    pick_phase: 1,
    picker_id: 20,
    drafting_team_id: 2,
    choice_id: 21,
    tie_facts: null,
    draft_style: 'snake',
    schema_version: 2,
    available_pool: recordedPool(
      kind === 'pick_committed' ? 'before_pick' : 'at_checkpoint',
    ),
    team_states: { '1': NORTH_STATE, '2': SOUTH_STATE },
    rounds: roundFacts.map((r) => ({ ...r })),
    previous_checkpoint_id: sequence > 1 ? cpId(sequence - 1) : null,
    superseded_checkpoint_id: null,
    transition: {},
    ...changes,
  } as DetailCheckpoint;
}

/** A checkpoint recorded before pool capture (schema v1). */
export function legacyCheckpoint(
  sequence: number,
  changes: Partial<DetailCheckpoint> = {},
): DetailCheckpoint {
  return checkpoint(sequence, {
    schema_version: 1,
    available_pool: { status: 'not_recorded' },
    ...changes,
  });
}

/** The page form of a checkpoint: pool players are detail-only. */
export function pageCheckpoint(cp: DraftCheckpoint): PageCheckpoint {
  const pool = cp.available_pool;
  if (pool.status !== 'recorded') return { ...cp, available_pool: pool };
  return {
    ...cp,
    available_pool: {
      status: 'recorded_summary',
      basis: pool.basis,
      size: pool.players.length,
    },
  };
}

export const states = {
  [NORTH_STATE]: northEnvelope,
  [SOUTH_STATE]: southEnvelope,
} as unknown as DraftHistoryPage['states'];

export function detail(cp: DetailCheckpoint): DraftCheckpointDetail {
  return {
    checkpoint: cp,
    states,
    people: people as DraftCheckpointDetail['people'],
  };
}

export const run = (id: string, active: boolean, latest: number | null) => ({
  id,
  origin: 'new_run' as 'new_run' | 'resumed_at_rollout',
  draft_style: 'snake',
  recorded_at: active ? '2026-11-27T18:00:00Z' : '2026-11-27T17:00:00Z',
  latest_sequence: latest,
  is_active: active,
});

export function page(
  checkpoints: DraftCheckpoint[],
  runId = RUN_ID,
  runs = [run(RUN_ID, true, 4), run(OLD_RUN_ID, false, 2)],
): DraftHistoryPage {
  return {
    runs,
    run_id: runId,
    checkpoints: checkpoints.map(pageCheckpoint),
    states,
    people: people as DraftHistoryPage['people'],
    next_cursor: null,
  };
}

/** The pinned display context for a checkpoint, with every fixture state and person. */
export function pinnedContext(
  cp: DraftCheckpoint = checkpoint(2),
  peopleOverride: Record<string, unknown> = people,
): PinnedContext {
  const context = resolveDisplayContext({
    pin: {
      tournamentId: 5,
      draftId: 9,
      runId: cp.run_id,
      pickNumber: cp.pick_number,
      selection: { mode: 'pinned', checkpointId: cp.id },
    },
    tournamentId: 5,
    draftId: 9,
    detail: {
      states,
      people: peopleOverride as DraftCheckpointDetail['people'],
      checkpoint: cp,
    },
  });
  if (context.mode !== 'pinned') throw new Error(context.mode);
  return context;
}
