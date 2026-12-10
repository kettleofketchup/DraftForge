// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { StaleDispatchError } from '~/components/herodraft/configuration/tokens';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import fixture from '../../../../backend/draft/tests/fixtures/configuration_full_state.json';
import {
  useHeroDraft,
  useResetHeroDraft,
  useSetReady,
  useSubmitChoice,
  useSubmitPick,
  useTriggerRoll,
} from '../useHeroDraft';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get, post } }));
vi.mock('~/lib/websocket', () => ({
  getWebSocketManager: () => ({
    connect: () => 'c',
    subscribe: () => () => {},
    disconnect: () => {},
    send: () => true,
  }),
}));

type Mutator = { mutateAsync: (vars: unknown) => Promise<unknown> };
const mutator = (hook: () => unknown) => () => hook() as Mutator;

let client: QueryClient;
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={client}>{children}</QueryClientProvider>
);
const store = () => useHeroDraftStore.getState();
beforeEach(() => {
  client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  get.mockReset();
  post.mockReset();
  store().reset();
  store().connect(1);
  store().acceptDraftState(fixture);
});

it('parses the draft query', async () => {
  get.mockResolvedValue({ data: fixture });
  const { result } = renderHook(() => useHeroDraft(1), { wrapper });
  await waitFor(() => expect(result.current.data).toEqual(fixture));
});

it.each([
  ['ready', mutator(useSetReady), (t: object) => t],
  ['roll', mutator(useTriggerRoll), (t: object) => t],
  [
    'choice',
    mutator(useSubmitChoice),
    (t: object) => ({ token: t, choiceType: 'side', value: 'dire' }),
  ],
  ['pick', mutator(useSubmitPick), (t: object) => ({ token: t, heroId: 1 })],
  ['reset', mutator(useResetHeroDraft), (t: object) => t],
] as const)(
  '%s mutation caches current results and drops stale ones',
  async (_n, hook, vars) => {
    post.mockResolvedValue({ data: fixture });
    const { result } = renderHook(hook, { wrapper });
    const fresh = store().captureDispatchToken()!;
    await act(() => result.current.mutateAsync(vars(fresh)));
    expect(client.getQueryData(['herodraft', 1])).toEqual(fixture);

    client.removeQueries();
    post.mockImplementation(async () => {
      store().revokeAcceptance('test');
      return { data: fixture };
    });
    await act(() =>
      expect(result.current.mutateAsync(vars(fresh))).rejects.toBeInstanceOf(
        StaleDispatchError,
      ),
    );
    expect(client.getQueryData(['herodraft', 1])).toBeUndefined();
  },
);
