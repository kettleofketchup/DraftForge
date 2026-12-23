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
      getState: vi.fn((_id: string) => ({ status: 'connected' })),
    },
  };
});
vi.mock('~/lib/websocket', () => ({ getWebSocketManager: () => manager }));
vi.mock('sonner', () => ({ toast: vi.fn() }));

const { useDraftWebSocketStore, DRAFT_EVENT_FLUSH_MS } =
  await import('~/store/draftWebSocketStore');
const { useUserStore } = await import('~/store/userStore');
const { useOrgStore } = await import('~/store/orgStore');
const { useUserCacheStore } = await import('~/store/userCacheStore');

const emit = (msg: unknown) => captured.handler!(msg);

const users = (mmr7 = 4380) => ({
  5: { pk: 5, username: 'ravenclaw', mmr: 4120 },
  7: { pk: 7, username: 'stormrider', mmr: mmr7 },
});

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
    latest_round: 100,
    draft_rounds: [{ pk: 100, pick_number: 1, captain: 5, choice: 7 }],
    users_remaining: [],
    draft_style: 'snake',
    tournament: {
      pk: 5,
      teams: [{ pk: 1, captain: 5, deputy_captain: null, members: [7] }],
    },
    ...overrides,
  }) as unknown as WebSocketDraftState;

const draftEvent = (pk: number, draftState: WebSocketDraftState) => ({
  type: 'draft_event',
  event: {
    pk,
    event_type: 'player_picked',
    payload: {},
    actor: null,
    created_at: '2026-12-23T00:00:00Z',
  },
  draft_state: draftState,
});

const applied = () => useDraftWebSocketStore.getState().draftState!;
const HELLO = { type: 'hello', features: ['omit_unchanged_users'] };

beforeEach(() => {
  vi.useFakeTimers();
  manager.send.mockClear();
  useDraftWebSocketStore.getState().reset();
  useUserCacheStore.getState().reset();
  useOrgStore.setState({ currentOrg: null });
  useUserStore.setState({ tournament: {} as never });
  useDraftWebSocketStore.getState().connect(1);
});
afterEach(() => {
  useDraftWebSocketStore.getState().disconnect();
  vi.useRealTimers();
});

describe('draftWebSocketStore users map sync', () => {
  it('resolves an omitted map from the initial_state map', () => {
    emit({
      type: 'initial_state',
      draft_state: state({ _users: users(), _users_v: 'v1' }),
    });
    emit(draftEvent(10, state({ _users_v: 'v1' })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);

    const s = applied();
    expect(s.draft_rounds[0].choice).toEqual(users()[7]);
    expect(s.draft_rounds[0].captain).toEqual(users()[5]);
    const team = s.tournament!.teams[0] as Record<string, unknown>;
    expect(team.captain).toEqual({ pk: 5, username: 'ravenclaw', mmr: 4120 });
    expect((team.members as unknown[])[0]).toEqual({
      pk: 7,
      username: 'stormrider',
      mmr: 4380,
    });
  });

  it("resolves a burst winner from a losing frame's map", () => {
    emit({
      type: 'initial_state',
      draft_state: state({ _users: users(), _users_v: 'v1' }),
    });
    const mapA = {
      ...users(4500),
      7: { pk: 7, username: 'stormrider_v2', mmr: 4500 },
    };
    emit(draftEvent(10, state({ _users: mapA, _users_v: 'v2' })));
    emit(draftEvent(11, state({ _users_v: 'v2', latest_round: 101 })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);

    const s = applied();
    expect(s.latest_round).toBe(101);
    expect(useDraftWebSocketStore.getState()._lastStateEventPk).toBe(11);
    expect(s.draft_rounds[0].choice).toMatchObject({ pk: 7, mmr: 4500 });
    expect(useUserCacheStore.getState().getById(7)?.username).toBe(
      'stormrider_v2',
    );
  });

  it('hydrates a legacy _users without _users_v', () => {
    emit({ type: 'initial_state', draft_state: state({ _users: users() }) });
    expect(applied().draft_rounds[0].choice).toEqual(users()[7]);
  });

  it('stores a state with neither _users nor _users_v unchanged', () => {
    emit({ type: 'initial_state', draft_state: state() });
    expect(applied().draft_rounds[0].choice).toBe(7);
    expect(applied().draft_rounds[0].captain).toBe(5);
  });

  it('sends hello on every initial_state', () => {
    emit({
      type: 'initial_state',
      draft_state: state({ _users: users(), _users_v: 'v1' }),
    });
    emit({
      type: 'initial_state',
      draft_state: state({ _users: users(), _users_v: 'v1' }),
    });
    expect(manager.send).toHaveBeenCalledTimes(2);
    expect(manager.send).toHaveBeenNthCalledWith(1, 'conn-1', HELLO);
    expect(manager.send).toHaveBeenNthCalledWith(2, 'conn-1', HELLO);
  });
});
