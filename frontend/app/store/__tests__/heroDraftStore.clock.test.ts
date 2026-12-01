// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../../backend/draft/tests/fixtures/configuration_full_state.json';

type Handler = (msg: unknown) => void;
const handlers: Handler[] = [];
const { send } = vi.hoisted(() => ({
  send: vi.fn((_connId: string, _msg: unknown) => true),
}));
vi.mock('~/lib/websocket', () => ({
  getWebSocketManager: () => ({
    connect: () => 'conn-1',
    subscribe: (_id: string, h: Handler) => {
      handlers.push(h);
      return () => {};
    },
    send,
    disconnect: () => {},
  }),
}));

const { useHeroDraftStore, getServerNowISO } =
  await import('~/store/heroDraftStore');

const T0 = Date.parse('2026-11-08T12:00:00.000Z');
const baseTick = {
  type: 'herodraft_tick',
  draft_state: 'drafting',
  current_round: 0,
  active_team_id: 1,
  round_started_at: null,
  round_grace_time_ms: 30000,
  team_a_id: 1,
  team_a_reserve_ms: 1,
  team_b_id: 2,
  team_b_reserve_ms: 1,
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(T0);
  handlers.length = 0;
  useHeroDraftStore.getState().connect(1);
  send.mockClear();
});
afterEach(() => {
  useHeroDraftStore.getState().disconnect();
  vi.useRealTimers();
});

const captain = { pk: 1, username: 'c', nickname: null, avatar: null };
const team = (id: number) => ({
  id,
  tournament_team: 30 + id,
  captain,
  team_name: `Team ${id}`,
  members: [captain],
  is_first_pick: null,
  is_radiant: null,
  reserve_time_remaining: 90000,
  is_ready: false,
  is_connected: false,
});
const heroDraft = {
  id: 2,
  game: 99,
  tournament_id: 8,
  state: 'waiting_for_captains',
  roll_winner: null,
  draft_teams: [team(1), team(2)],
  rounds: [],
  current_round: null,
  draft_config: fixture.draft_config,
  configuration_revision: 1,
  created_at: '2026-05-19T00:00:00Z',
  updated_at: '2026-05-19T00:00:00Z',
};

const heartbeatSends = () =>
  send.mock.calls.filter(
    ([, msg]) => (msg as { type?: string })?.type === 'heartbeat',
  ).length;

describe('heroDraftStore heartbeat (characterisation)', () => {
  it('a second startHeartbeat while running starts no second loop', () => {
    useHeroDraftStore.getState().startHeartbeat();
    useHeroDraftStore.getState().startHeartbeat();
    expect(heartbeatSends()).toBe(1);
    vi.advanceTimersByTime(3000);
    expect(heartbeatSends()).toBe(2);
  });

  it('stopHeartbeat stops the loop', () => {
    useHeroDraftStore.getState().startHeartbeat();
    vi.advanceTimersByTime(3000);
    useHeroDraftStore.getState().stopHeartbeat();
    vi.advanceTimersByTime(9000);
    expect(heartbeatSends()).toBe(2);
  });

  it('startHeartbeat while not connected sends nothing and arms no loop', () => {
    useHeroDraftStore.getState().disconnect();
    send.mockClear();
    useHeroDraftStore.getState().startHeartbeat();
    vi.advanceTimersByTime(9000);
    expect(heartbeatSends()).toBe(0);
    // had the disconnected call armed a loop, the "already running" guard would swallow this immediate send
    useHeroDraftStore.getState().connect(1);
    useHeroDraftStore.getState().startHeartbeat();
    expect(heartbeatSends()).toBe(1);
  });
});

describe('heroDraftStore clock offset (characterisation)', () => {
  it('captures server_time - receivedAt on a tick', () => {
    handlers[0]({
      ...baseTick,
      server_time: new Date(T0 + 5_000).toISOString(),
    });
    expect(useHeroDraftStore.getState().serverClockOffsetMs).toBe(5_000);
  });

  it('a tick delivered late does not shift the offset', () => {
    handlers[0]({ ...baseTick, server_time: new Date(T0).toISOString() });
    vi.setSystemTime(T0 + 2_500);
    handlers[0]({
      ...baseTick,
      server_time: new Date(T0 + 1_000).toISOString(),
    });
    expect(useHeroDraftStore.getState().serverClockOffsetMs).toBe(0);
  });

  it('initial_state server_time seeds the offset before the first tick', () => {
    handlers[0]({
      type: 'initial_state',
      draft_state: { ...heroDraft, id: 1 },
      server_time: new Date(T0 + 4_000).toISOString(),
    });
    expect(useHeroDraftStore.getState().serverClockOffsetMs).toBe(4_000);
    expect(useHeroDraftStore.getState().draft?.id).toBe(1);
  });

  it('falls back to offset 0 on an unparseable server_time', () => {
    handlers[0]({ ...baseTick, server_time: 'not-a-date' });
    expect(useHeroDraftStore.getState().serverClockOffsetMs).toBe(0);
  });

  it('getServerNowISO uses the local clock when the offset is 0', () => {
    useHeroDraftStore.setState({ serverClockOffsetMs: 0 });
    expect(getServerNowISO()).toBe(new Date(T0).toISOString());
    useHeroDraftStore.setState({ serverClockOffsetMs: 2_500 });
    expect(getServerNowISO()).toBe(new Date(T0 + 2_500).toISOString());
  });
});

describe('heroDraftStore tick timer_enabled', () => {
  it('stores timer_enabled from the tick when present', () => {
    handlers[0]({
      ...baseTick,
      server_time: new Date(T0).toISOString(),
      timer_enabled: false,
    });
    expect(useHeroDraftStore.getState().tick?.timer_enabled).toBe(false);
  });

  it('leaves timer_enabled undefined for ticks without it', () => {
    handlers[0]({ ...baseTick, server_time: new Date(T0).toISOString() });
    expect(useHeroDraftStore.getState().tick?.timer_enabled).toBeUndefined();
  });
});
