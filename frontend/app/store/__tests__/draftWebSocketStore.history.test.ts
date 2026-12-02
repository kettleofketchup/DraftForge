// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WebSocketDraftState } from '~/types/draftEvent';

type Handler = (msg: unknown) => void;
const { manager, captured } = vi.hoisted(() => {
  const captured: { handler: Handler | null } = { handler: null };
  return {
    captured,
    manager: {
      connect: vi.fn((_url: string, _opts: unknown) => 'conn-1'),
      subscribe: vi.fn((_id: string, cb: Handler) => {
        captured.handler = cb;
        return () => {};
      }),
      send: vi.fn((_id: string, _msg: unknown) => true),
    },
  };
});
vi.mock('~/lib/websocket', () => ({ getWebSocketManager: () => manager }));
vi.mock('sonner', () => ({ toast: vi.fn() }));

const { useDraftWebSocketStore } = await import('~/store/draftWebSocketStore');
const { useUserStore } = await import('~/store/userStore');
const { useTournamentStore } = await import('~/store/tournamentStore');
const { draftWsSelectors } = await import('~/store/draftWebSocketStore');

const emit = (msg: unknown) => captured.handler!(msg);
const state = (overrides: Record<string, unknown> = {}): WebSocketDraftState =>
  ({
    pk: 1,
    state: 'drafting',
    clock_armed: false,
    paused_at: null,
    resuming_until: null,
    is_manual_pause: false,
    draft_options: {
      timer_enabled: false,
      grace_time_ms: 0,
      reserve_time_ms: 0,
      timeout_action: 'skip',
    },
    latest_round: null,
    draft_rounds: [],
    users_remaining: [1],
    draft_style: 'snake',
    tournament: { pk: 5, teams: [] },
    _users: {
      1: {
        pk: 1,
        username: 'dc_handle',
        discordNickname: 'GwaihirTheWindlord',
        guildNickname: 'DragonClaw',
      },
    },
    ...overrides,
  }) as unknown as WebSocketDraftState;

const RUN = '0b5d7a52-1111-4c3e-9a65-000000000001';
const CP2 = '9a0e0000-0000-4000-8000-000000000002';
const CP5 = '9a0e0000-0000-4000-8000-000000000005';
const pinned = {
  tournamentId: 5,
  draftId: 1,
  runId: RUN,
  pickNumber: 2,
  selection: { mode: 'pinned' as const, checkpointId: CP2 },
};

beforeEach(() => {
  vi.useFakeTimers();
  useDraftWebSocketStore.getState().reset();
  useUserStore.setState({ tournament: {} as never });
  useTournamentStore.setState({ draftHistory: null });
  useDraftWebSocketStore.getState().connect(1);
});
afterEach(() => {
  useDraftWebSocketStore.getState().disconnect();
  vi.useRealTimers();
});

describe('draftWebSocketStore history metadata', () => {
  it('exposes the live history pointer from the snapshot', () => {
    emit({
      type: 'initial_state',
      draft_state: state({
        history: { active_run_id: RUN, latest_sequence: 2 },
        draft_rounds: [
          {
            pk: 11,
            committed_checkpoint_id: CP2,
            history_availability: 'captured',
          },
        ],
      }),
    });
    const s = useDraftWebSocketStore.getState();
    expect(draftWsSelectors.historyMeta(s)).toEqual({
      active_run_id: RUN,
      latest_sequence: 2,
    });
    expect(s.draftState?.draft_rounds[0].committed_checkpoint_id).toBe(CP2);
  });

  it('never changes the selected checkpoint on undo or a later pick', () => {
    useTournamentStore.getState().selectDraftHistory(pinned);
    emit({
      type: 'draft_event',
      event: { pk: 50, event_type: 'pick_undone', payload: {} },
      draft_state: state({
        history: { active_run_id: RUN, latest_sequence: 5 },
        draft_rounds: [
          {
            pk: 11,
            committed_checkpoint_id: null,
            history_availability: 'not_picked',
          },
          {
            pk: 12,
            committed_checkpoint_id: CP5,
            history_availability: 'captured',
          },
        ],
      }),
    });
    vi.runAllTimers();
    expect(
      draftWsSelectors.historyMeta(useDraftWebSocketStore.getState()),
    ).toEqual({ active_run_id: RUN, latest_sequence: 5 });
    expect(useTournamentStore.getState().draftHistory).toEqual(pinned);
  });

  it('drops malformed history metadata instead of trusting it', () => {
    emit({
      type: 'initial_state',
      draft_state: state({
        history: { active_run_id: 'not-a-uuid', latest_sequence: 2 },
        draft_rounds: [{ pk: 11, committed_checkpoint_id: 'bad' }],
      }),
    });
    const s = useDraftWebSocketStore.getState();
    expect(draftWsSelectors.historyMeta(s)).toBeNull();
    expect(s.draftState?.draft_rounds[0]).not.toHaveProperty(
      'committed_checkpoint_id',
    );
  });
});
