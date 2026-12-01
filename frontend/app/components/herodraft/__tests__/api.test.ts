// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import fixture from '../../../../../backend/draft/tests/fixtures/configuration_full_state.json';
import * as draftApi from '../api';
import { StaleDispatchError } from '../configuration/tokens';

const { get, post, logError } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  logError: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, post } }));
vi.mock('~/lib/logger', () => ({
  getLogger: () => ({
    debug: vi.fn(),
    info: vi.fn(),
    warn: vi.fn(),
    error: logError,
  }),
}));
vi.mock('~/lib/websocket', () => ({
  getWebSocketManager: () => ({
    connect: () => 'c',
    subscribe: () => () => {},
    disconnect: () => {},
    send: () => true,
  }),
}));

const store = () => useHeroDraftStore.getState();
const accept = () => {
  store().reset();
  store().connect(1);
  expect(store().acceptDraftState(fixture)).toBe(true);
  return store().captureDispatchToken()!;
};
beforeEach(() => {
  get.mockReset();
  post.mockReset();
  logError.mockReset();
});

const gated: [
  string,
  (t: ReturnType<typeof accept>) => Promise<unknown>,
  string,
][] = [
  ['ready', (t) => draftApi.setReady(t), '/herodraft/1/set-ready/'],
  ['roll', (t) => draftApi.triggerRoll(t), '/herodraft/1/trigger-roll/'],
  [
    'choice',
    (t) => draftApi.submitChoice(t, 'side', 'radiant'),
    '/herodraft/1/submit-choice/',
  ],
  ['pick', (t) => draftApi.submitPick(t, 1), '/herodraft/1/submit-pick/'],
  ['abandon', (t) => draftApi.abandonDraft(t), '/herodraft/1/abandon/'],
  ['reset', (t) => draftApi.resetDraft(t), '/herodraft/1/reset/'],
  ['pause', (t) => draftApi.pauseDraft(t), '/herodraft/1/pause/'],
  ['resume', (t) => draftApi.resumeDraft(t), '/herodraft/1/resume/'],
];

describe.each(gated)('%s mutation', (_name, call, path) => {
  it('posts with the latest token and parses the response', async () => {
    const token = accept();
    post.mockResolvedValue({ data: fixture });
    await expect(call(token)).resolves.toEqual(fixture);
    expect(post.mock.calls[0][0]).toBe(path);
  });
  it('never reacquires authorization from a numeric draft ID', async () => {
    accept();
    post.mockResolvedValue({ data: fixture });
    await expect(call(1 as never)).rejects.toBeInstanceOf(StaleDispatchError);
    expect(post).not.toHaveBeenCalled();
  });
  it('refuses a stale token before dispatch', async () => {
    const token = accept();
    store().revokeAcceptance('test');
    expect(store().acceptDraftState(fixture)).toBe(true);
    await expect(call(token)).rejects.toBeInstanceOf(StaleDispatchError);
    expect(post).not.toHaveBeenCalled();
  });
  it('drops a result whose token was revoked in flight', async () => {
    const token = accept();
    post.mockImplementation(async () => {
      store().revokeAcceptance('test');
      return { data: fixture };
    });
    await expect(call(token)).rejects.toBeInstanceOf(StaleDispatchError);
  });
  it('rejects malformed responses as a contract defect and revokes acceptance', async () => {
    const token = accept();
    post.mockResolvedValue({ data: { id: 1, rounds: 'bad' } });
    await expect(call(token)).rejects.toBeInstanceOf(ZodError);
    expect(logError).toHaveBeenCalledWith(
      'herodraft_response_contract_defect',
      expect.not.objectContaining({ data: expect.anything() }),
    );
    expect(store().isDispatchTokenCurrent(token)).toBe(false);
    expect(store().recoveryRequested).toBe(true);
  });
});

describe('response identity', () => {
  it('does not replace WS-owned state with an older REST body', async () => {
    const token = accept();
    post.mockResolvedValue({ data: { ...fixture, state: 'drafting' } });
    await draftApi.setReady(token);
    expect(store().draft?.state).toBe(fixture.state);
    expect(store().isDispatchTokenCurrent(token)).toBe(true);
  });
  it.each([
    ['revision', { configuration_revision: 2 }],
    ['unsupported', { draft_config: null }],
  ])('revokes on a %s change in the response', async (_n, patch) => {
    const token = accept();
    post.mockResolvedValue({ data: { ...fixture, ...patch } });
    await expect(draftApi.setReady(token)).rejects.toBeInstanceOf(
      StaleDispatchError,
    );
    expect(store().isDispatchTokenCurrent(token)).toBe(false);
    expect(store().recoveryRequested).toBe(true);
  });
});

describe('bracket reset', () => {
  it('resets a draft this tab has not opened without a token', async () => {
    store().reset();
    post.mockResolvedValue({ data: { ...fixture, id: 5, pk: 5 } });
    await expect(draftApi.resetDraft(5)).resolves.toMatchObject({ id: 5 });
  });
  it('refuses a bare-ID reset of the open but unsupported draft', async () => {
    accept();
    store().revokeAcceptance('test');
    await expect(draftApi.resetDraft(1)).rejects.toBeInstanceOf(
      StaleDispatchError,
    );
    expect(post).not.toHaveBeenCalled();
  });
});

describe('ungated reads', () => {
  it('parses get and create without requiring an accepted draft', async () => {
    store().reset();
    get.mockResolvedValue({ data: fixture });
    post.mockResolvedValue({ data: fixture });
    await expect(draftApi.getHeroDraft(1)).resolves.toEqual(fixture);
    await expect(draftApi.createHeroDraft(9)).resolves.toEqual(fixture);
    get.mockResolvedValue({ data: { id: 'x' } });
    await expect(draftApi.getHeroDraft(1)).rejects.toBeInstanceOf(ZodError);
  });
  it('parses event and availability lists', async () => {
    get.mockResolvedValueOnce({
      data: [
        {
          id: 1,
          event_type: 'x',
          draft_team: null,
          metadata: {},
          created_at: 'now',
        },
      ],
    });
    await expect(draftApi.listEvents(1)).resolves.toHaveLength(1);
    get.mockResolvedValueOnce({ data: { available_heroes: ['1'] } });
    await expect(draftApi.listAvailableHeroes(1)).rejects.toBeInstanceOf(
      ZodError,
    );
  });
});
