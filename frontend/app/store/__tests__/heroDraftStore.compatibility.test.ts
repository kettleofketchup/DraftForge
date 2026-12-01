// @vitest-environment jsdom
import { beforeEach, expect, it, vi } from 'vitest';
import fixture from '../../../../backend/draft/tests/fixtures/configuration_full_state.json';
import { useHeroDraftStore } from '../heroDraftStore';
const { transport } = vi.hoisted(() => ({
  transport: {
    emit: (_raw: unknown) => {},
    state: (_s: unknown) => {},
    send: vi.fn(() => true),
  },
}));
vi.mock('~/lib/websocket', () => ({
  getWebSocketManager: () => ({
    connect: (_url: string, opts: { onStateChange: (s: unknown) => void }) => {
      transport.state = opts.onStateChange;
      return 'conn';
    },
    subscribe: (_id: string, handler: (raw: unknown) => void) => {
      transport.emit = handler;
      return () => {};
    },
    disconnect: () => {},
    send: transport.send,
  }),
}));
const store = () => useHeroDraftStore.getState();
const initial = (
  config: unknown = fixture.draft_config,
  revision: unknown = 1,
) =>
  transport.emit({
    type: 'initial_state',
    draft_state: {
      ...fixture,
      draft_config: config,
      configuration_revision: revision,
    },
  });
beforeEach(() => {
  store().reset();
  store().connect(1);
  transport.state({ status: 'connected', error: null, reconnectAttempts: 0 });
  transport.send.mockClear();
});
it('accepts REST and WS through one boundary and keeps generation stable on ordinary updates', () => {
  expect(store().captureDispatchToken()).toBeNull();
  expect(store().acceptDraftState(fixture)).toBe(true);
  const token = store().captureDispatchToken()!;
  initial();
  expect(store().isDispatchTokenCurrent(token)).toBe(true);
  expect(store().acceptanceGeneration).toBe(token.acceptance_generation);
});
it('revokes tokens across same-round unsupported recovery and revision changes', () => {
  initial();
  const token = store().captureDispatchToken()!;
  initial({ ...fixture.draft_config, game_type: 2 });
  expect(store().draft).toBeNull();
  expect(store().captureDispatchToken()).toBeNull();
  initial();
  expect(store().isDispatchTokenCurrent(token)).toBe(false);
  const recovered = store().captureDispatchToken()!;
  initial(fixture.draft_config, 2);
  expect(store().isDispatchTokenCurrent(recovered)).toBe(false);
  expect(store().captureDispatchToken()?.configuration_revision).toBe(2);
});
it('revokes on malformed current full frames and requests recovery without raw data', () => {
  initial();
  const token = store().captureDispatchToken()!;
  transport.emit({
    type: 'initial_state',
    draft_state: { id: 1, rounds: 'broken' },
  });
  expect(store().isDispatchTokenCurrent(token)).toBe(false);
  expect(store().recoveryRequested).toBe(true);
  expect(store().draft).toBeNull();
});
it('publishes revocation and the recovery request in one store update', () => {
  initial();
  const observed: Array<[string, boolean]> = [];
  const unsub = useHeroDraftStore.subscribe((s) =>
    observed.push([s.compatibility.status, s.recoveryRequested]),
  );
  store().acceptDraftState({
    ...fixture,
    draft_config: { ...fixture.draft_config, game_type: 2 },
  });
  unsub();
  expect(observed).toEqual([['unsupported', true]]);
});
it('quarantines invalid event state atomically and never replays its hero event on recovery', () => {
  initial();
  const observed: unknown[] = [];
  const unsub = useHeroDraftStore.subscribe((s) => observed.push(s.lastEvent));
  transport.emit({
    type: 'herodraft_event',
    event_type: 'hero_selected',
    metadata: { hero_id: 1 },
    draft_state: { ...fixture, draft_config: null },
  });
  initial();
  unsub();
  expect(observed.every((event) => event === null)).toBe(true);
  expect(store().lastEvent).toBeNull();
});
it('consumes accepted events only once per generation', () => {
  initial();
  transport.emit({
    type: 'herodraft_event',
    event_type: 'hero_selected',
    metadata: { hero_id: 1 },
    draft_state: fixture,
  });
  const generation = store().acceptanceGeneration;
  expect(store().consumeLastEvent(generation)?.event_type).toBe(
    'hero_selected',
  );
  expect(store().consumeLastEvent(generation)).toBeNull();
});
it('disconnect, reconnect and requested identity switch synchronously revoke tokens', () => {
  initial();
  const token = store().captureDispatchToken()!;
  store().disconnect();
  expect(store().isDispatchTokenCurrent(token)).toBe(false);
  store().connect(1);
  initial();
  expect(store().isDispatchTokenCurrent(token)).toBe(false);
  store().connect(2);
  expect(store().draft).toBeNull();
  expect(store().captureDispatchToken()).toBeNull();
  initial();
  expect(store().captureDispatchToken()).toBeNull();
});
it('ignores old transport callbacks after a switch', () => {
  initial();
  const old = transport.emit;
  store().connect(2);
  store().acceptDraftState({ ...fixture, id: 2 });
  old({ type: 'initial_state', draft_state: fixture });
  expect(store().draft?.id).toBe(2);
});
it('refuses every captured chat action after recovery while fresh actions work', () => {
  initial();
  const token = store().captureDispatchToken()!;
  store().revokeAcceptance('test');
  initial();
  expect(store().sendChat('hello', token)).toBeNull();
  expect(store().suggestHero('suggest_pick', 1, token)).toBeNull();
  expect(store().unsuggestHero('suggest_pick', 1, token)).toBeNull();
  expect(transport.send).not.toHaveBeenCalled();
  expect(
    store().sendChat('fresh', store().captureDispatchToken()!),
  ).not.toBeNull();
});
