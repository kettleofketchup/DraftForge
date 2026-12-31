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

const {
  useDraftWebSocketStore,
  DRAFT_EVENT_FLUSH_MS,
  USERS_REQUEST_TIMEOUT_MS,
} = await import('~/store/draftWebSocketStore');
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

const draftEvent = (
  pk: number,
  draftState: WebSocketDraftState,
  eventType = 'player_picked',
) => ({
  type: 'draft_event',
  event: {
    pk,
    event_type: eventType,
    payload: {},
    actor: null,
    created_at: '2026-12-23T00:00:00Z',
  },
  draft_state: draftState,
});

const applied = () => useDraftWebSocketStore.getState().draftState!;
const HELLO = { type: 'hello', features: ['omit_unchanged_users'] };
const USERS_REQUEST = { type: 'users_request' };
const usersRequests = () =>
  manager.send.mock.calls.filter(
    ([, msg]) => (msg as { type?: string }).type === 'users_request',
  ).length;

beforeEach(() => {
  vi.useFakeTimers();
  manager.send.mockClear();
  manager.getState.mockImplementation(() => ({ status: 'connected' }));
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

describe('draftWebSocketStore users map recovery', () => {
  const start = () =>
    emit({
      type: 'initial_state',
      draft_state: state({ _users: users(), _users_v: 'v1' }),
    });
  const holdPk12 = () => {
    start();
    manager.send.mockClear();
    emit(
      draftEvent(
        12,
        state({ _users_v: 'v9', latest_round: 101 }),
        'round_started',
      ),
    );
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);
  };
  const usersMapV9 = () =>
    emit({ type: 'users_map', _users_v: 'v9', _users: users(4999) });

  it('holds an unknown version and applies it from users_map', () => {
    start();
    const initialBoard = applied();
    manager.send.mockClear();
    emit(
      draftEvent(
        12,
        state({ _users_v: 'v9', latest_round: 101 }),
        'round_started',
      ),
    );
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);

    const store = useDraftWebSocketStore.getState();
    expect(store.draftState).toBe(initialBoard);
    expect(store.events[0].pk).toBe(12);
    expect(store._lastStateEventPk).toBeNull();
    expect(manager.send).toHaveBeenCalledTimes(1);
    expect(manager.send).toHaveBeenCalledWith('conn-1', USERS_REQUEST);

    usersMapV9();
    const after = useDraftWebSocketStore.getState();
    expect(after.draftState!.draft_rounds[0].choice).toEqual(users(4999)[7]);
    expect(after._lastStateEventPk).toBe(12);
    expect(after.forceJumpToRoundPk).toBe(101);
  });

  it('re-requests after the timeout, only while connected', () => {
    holdPk12();
    expect(usersRequests()).toBe(1);
    vi.advanceTimersByTime(USERS_REQUEST_TIMEOUT_MS);
    expect(usersRequests()).toBe(2);
    manager.getState.mockImplementation(() => ({ status: 'reconnecting' }));
    vi.advanceTimersByTime(USERS_REQUEST_TIMEOUT_MS * 3);
    expect(usersRequests()).toBe(2);
  });

  it('drops the hold when a newer state with users applies', () => {
    holdPk12();
    emit(
      draftEvent(
        13,
        state({ _users: users(4700), _users_v: 'v10', latest_round: 102 }),
      ),
    );
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);
    const board = applied();
    expect(board.latest_round).toBe(102);

    usersMapV9();
    expect(applied()).toBe(board);
    expect(useDraftWebSocketStore.getState()._lastStateEventPk).toBe(13);
    vi.advanceTimersByTime(USERS_REQUEST_TIMEOUT_MS * 2);
    expect(usersRequests()).toBe(1);
  });

  it('drops the hold on initial_state', () => {
    holdPk12();
    start();
    const board = applied();
    usersMapV9();
    expect(applied()).toBe(board);
    expect(useDraftWebSocketStore.getState()._lastStateEventPk).toBeNull();
    vi.advanceTimersByTime(USERS_REQUEST_TIMEOUT_MS * 2);
    expect(usersRequests()).toBe(1);
  });

  it('keeps the last map across a reused socket', () => {
    start();
    useDraftWebSocketStore.getState().disconnect();
    useDraftWebSocketStore.getState().connect(1);
    emit(draftEvent(12, state({ _users_v: 'v1' })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);

    expect(applied().draft_rounds[0].choice).toEqual(users()[7]);
    expect(manager.send).not.toHaveBeenCalledWith('conn-1', USERS_REQUEST);
  });

  it('drops the hold on disconnect', () => {
    holdPk12();
    useDraftWebSocketStore.getState().disconnect();
    vi.advanceTimersByTime(USERS_REQUEST_TIMEOUT_MS * 2);
    expect(usersRequests()).toBe(1);
  });

  it('keeps the newer cache MMR when an older full frame arrives late', () => {
    const orgUsers = (mmr7: number) => ({
      5: { pk: 5, username: 'ravenclaw', mmr: 4120, orgUserPk: 50 },
      7: { pk: 7, username: 'stormrider', mmr: mmr7, orgUserPk: 70 },
    });
    const orgState = (o: Record<string, unknown>) =>
      state({ organization_pk: 9, ...o });
    const orgMmrs = () =>
      Object.values(useUserCacheStore.getState().getById(7)!.orgData[9].mmrs);

    emit({
      type: 'initial_state',
      draft_state: orgState({ _users: orgUsers(4380), _users_v: 'v1' }),
    });
    emit(draftEvent(11, orgState({ _users: orgUsers(4600), _users_v: 'v2' })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);
    expect(orgMmrs()).toContain(4600);

    emit(draftEvent(10, orgState({ _users: orgUsers(4380), _users_v: 'v1' })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);
    expect(useDraftWebSocketStore.getState()._lastStateEventPk).toBe(11);
    expect(orgMmrs()).toContain(4600);
    expect(orgMmrs()).not.toContain(4380);

    emit(draftEvent(12, orgState({ _users_v: 'v1', latest_round: 101 })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);
    expect(useDraftWebSocketStore.getState()._lastStateEventPk).toBe(12);
    expect(applied().draft_rounds[0].choice).toMatchObject({
      pk: 7,
      mmr: 4380,
    });
    expect(manager.send).not.toHaveBeenCalledWith('conn-1', USERS_REQUEST);
  });
});

describe('draftWebSocketStore roster extras', () => {
  const rosterUsers = (mmr9 = 3900) => ({
    ...users(),
    8: { pk: 8, username: 'ashwalker', mmr: 3700 },
    9: { pk: 9, username: 'frostbite', mmr: mmr9 },
  });
  const rosterTeam = {
    pk: 1,
    captain: 5,
    members: [7],
    dropin_members: [8],
    left_members: [9],
  };
  const rosterState = (o: Record<string, unknown> = {}) =>
    state({
      tournament: { pk: 5, teams: [rosterTeam] },
      draft_rounds: [
        { pk: 100, pick_number: 1, captain: 5, choice: 7, team: rosterTeam },
      ],
      ...o,
    });
  const team = () =>
    applied().tournament!.teams[0] as unknown as Record<string, unknown>;

  it('resolves dropin and left members after a draft event', () => {
    emit({
      type: 'initial_state',
      draft_state: rosterState({ _users: rosterUsers(), _users_v: 'v1' }),
    });
    emit(draftEvent(10, rosterState({ _users_v: 'v1' })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);

    expect(team().dropin_members).toEqual([rosterUsers()[8]]);
    expect(team().left_members).toEqual([rosterUsers()[9]]);
    const roundTeam = applied().draft_rounds[0].team as Record<string, unknown>;
    expect(roundTeam.dropin_members).toEqual([rosterUsers()[8]]);
    expect(roundTeam.left_members).toEqual([rosterUsers()[9]]);
  });

  it('resolves held dropin and left members once users_map arrives', () => {
    emit({
      type: 'initial_state',
      draft_state: rosterState({ _users: users(), _users_v: 'v1' }),
    });
    emit(draftEvent(12, rosterState({ _users_v: 'v9' })));
    vi.advanceTimersByTime(DRAFT_EVENT_FLUSH_MS);
    expect(useDraftWebSocketStore.getState()._lastStateEventPk).toBeNull();

    emit({ type: 'users_map', _users_v: 'v9', _users: rosterUsers(4100) });
    expect(team().dropin_members).toEqual([rosterUsers()[8]]);
    expect(team().left_members).toEqual([rosterUsers(4100)[9]]);
  });

  it('falls back to a pk stub for roster extras missing from the map', () => {
    emit({
      type: 'initial_state',
      draft_state: rosterState({ _users: users(), _users_v: 'v1' }),
    });
    expect(team().members).toEqual([users()[7]]);
    expect(team().dropin_members).toEqual([{ pk: 8 }]);
    expect(team().left_members).toEqual([{ pk: 9 }]);
  });
});
