// @vitest-environment jsdom
import {
  QueryClient,
  QueryClientProvider,
  focusManager,
} from '@tanstack/react-query';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { AxiosError, type AxiosResponse } from 'axios';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventType } from '~/components/events/schemas';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { getManagedEvents } from '../api';
import {
  applyEventToManagedList,
  managedEventsKey,
  useManagedEvents,
} from '../queries';
import type { ManagedEvents } from '../schemas';
import { managedEvent, managedEvents } from './fixtures';

vi.mock('../api', () => ({ getManagedEvents: vi.fn() }));

const VIEWER = 1091;
const OTHER = 1092;
const fetchMock = vi.mocked(getManagedEvents);

const NO_ROLES = {
  admin_organization_ids: [],
  staff_organization_ids: [],
  admin_league_ids: [],
  staff_league_ids: [],
};

function setUser(
  pk: number | null,
  roles: Partial<UserType> = { staff_organization_ids: [7] },
): void {
  useUserStore.setState({
    currentUser: (pk == null
      ? {}
      : { pk, username: `u${pk}`, ...roles }) as UserType,
    currentUserStatus: 'resolved',
  });
}

function httpError(status: number): AxiosError {
  return new AxiosError('failed', undefined, undefined, undefined, {
    status,
  } as AxiosResponse);
}

function deferred(): {
  promise: Promise<ManagedEvents>;
  resolve: (data: ManagedEvents) => void;
  reject: (error: unknown) => void;
} {
  let resolve!: (data: ManagedEvents) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<ManagedEvents>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup() {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: true,
        retry: 1,
        retryDelay: 0,
      },
    },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useManagedEvents(), { wrapper });
  const settle = () => waitFor(() => expect(client.isFetching()).toBe(0));
  const refetch = async () => {
    await act(() => client.invalidateQueries({ queryKey: ['events'] }));
    await settle();
  };
  return { client, result, settle, refetch };
}

type Hook = ReturnType<typeof setup>;

async function setupFailedFirstLoad(): Promise<Hook> {
  fetchMock.mockRejectedValue(httpError(500));
  const hook = setup();
  await waitFor(() => expect(hook.result.current.status).toBe('error'));
  await hook.settle();
  return hook;
}

async function setupReady(): Promise<Hook> {
  fetchMock.mockResolvedValue(managedEvents());
  const hook = setup();
  await waitFor(() => expect(hook.result.current.status).toBe('ready'));
  return hook;
}

function pressRetry({ result }: Hook): void {
  const view = result.current;
  if (view.status !== 'error') throw new Error(`no retry while ${view.status}`);
  act(() => view.retry());
}

function refocusWindow(): void {
  act(() => {
    focusManager.setFocused(false);
    focusManager.setFocused(true);
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  setUser(VIEWER);
});

afterEach(() => {
  cleanup();
  focusManager.setFocused(undefined);
});

describe('useManagedEvents makes no request', () => {
  it.each([
    ['there is no user', () => setUser(null)],
    ['every role list is empty', () => setUser(VIEWER, NO_ROLES)],
    ['the role lists are missing', () => setUser(VIEWER, {})],
    [
      'the user is still loading',
      () => useUserStore.setState({ currentUserStatus: 'loading' }),
    ],
    [
      'the user is unknown',
      () => useUserStore.setState({ currentUserStatus: 'unknown' }),
    ],
  ])('when %s', async (_name, arrange) => {
    arrange();
    const { result, settle } = setup();
    await settle();
    expect(result.current).toEqual({ status: 'hidden' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('useManagedEvents', () => {
  it.each([
    'admin_organization_ids',
    'staff_organization_ids',
    'admin_league_ids',
    'staff_league_ids',
  ] as const)('loads the list for a viewer with only %s', async (list) => {
    setUser(VIEWER, { ...NO_ROLES, [list]: [3] });
    const { result } = await setupReady();
    expect(result.current).toEqual({
      status: 'ready',
      viewerPk: VIEWER,
      data: managedEvents(),
    });
  });

  it('is hidden while the first request is pending', async () => {
    fetchMock.mockReturnValue(deferred().promise);
    const { result } = setup();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(result.current).toEqual({ status: 'hidden' });
  });

  it.each([
    ['the response is for another viewer', { viewer_pk: OTHER }],
    ['the server finds no role', { has_role: false }],
  ])('is hidden when %s', async (_name, overrides) => {
    const body = managedEvents(overrides);
    fetchMock.mockResolvedValue(body);
    const { client, result } = setup();
    await waitFor(() =>
      expect(client.getQueryData(managedEventsKey(VIEWER))).toEqual(body),
    );
    expect(result.current).toEqual({ status: 'hidden' });
  });

  it.each([401, 403])(
    'is hidden after a first load %i, without retrying',
    async (status) => {
      fetchMock.mockRejectedValue(httpError(status));
      const { client, result } = setup();
      await waitFor(() =>
        expect(client.getQueryState(managedEventsKey(VIEWER))?.status).toBe(
          'error',
        ),
      );
      expect(result.current).toEqual({ status: 'hidden' });
      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it('shows the error after one retry, and recovers', async () => {
    const hook = await setupFailedFirstLoad();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(hook.result.current).toMatchObject({
      status: 'error',
      retrying: false,
    });

    fetchMock.mockResolvedValue(managedEvents());
    pressRetry(hook);
    await waitFor(() => expect(hook.result.current.status).toBe('ready'));
  });

  it.each([
    ['retry()', pressRetry],
    ['a window focus', refocusWindow],
  ])('keeps the error while %s refetches', async (_name, trigger) => {
    const hook = await setupFailedFirstLoad();
    const next = deferred();
    fetchMock.mockReturnValue(next.promise);
    trigger(hook);
    await waitFor(() =>
      expect(hook.result.current).toMatchObject({
        status: 'error',
        retrying: true,
      }),
    );

    await act(async () => next.reject(httpError(500)));
    await hook.settle();
    expect(hook.result.current).toMatchObject({
      status: 'error',
      retrying: false,
    });
  });

  it('stays hidden once a retry is refused', async () => {
    const hook = await setupFailedFirstLoad();
    fetchMock.mockRejectedValue(httpError(403));
    pressRetry(hook);
    await waitFor(() => expect(hook.result.current.status).toBe('hidden'));

    fetchMock.mockClear();
    fetchMock.mockReturnValue(deferred().promise);
    refocusWindow();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(hook.result.current).toEqual({ status: 'hidden' });
  });

  it("does not show one viewer's failure to the next", async () => {
    const hook = await setupFailedFirstLoad();
    fetchMock.mockClear();
    fetchMock.mockReturnValue(deferred().promise);
    act(() => setUser(OTHER));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(hook.result.current).toEqual({ status: 'hidden' });
  });

  it.each([401, 403])(
    'hides loaded rows after a %i refetch',
    async (status) => {
      const { result, refetch } = await setupReady();
      fetchMock.mockClear();
      fetchMock.mockRejectedValue(httpError(status));
      await refetch();
      expect(result.current).toEqual({ status: 'hidden' });
      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it('keeps loaded rows after a 500 refetch', async () => {
    const { client, result, refetch } = await setupReady();
    fetchMock.mockRejectedValue(httpError(500));
    await refetch();
    expect(client.getQueryState(managedEventsKey(VIEWER))?.status).toBe(
      'error',
    );
    expect(result.current).toMatchObject({
      status: 'ready',
      data: managedEvents(),
    });
  });

  it('hides loaded rows when the roles are gone', async () => {
    const { client, result } = await setupReady();
    act(() => setUser(VIEWER, NO_ROLES));
    expect(client.getQueryData(managedEventsKey(VIEWER))).toBeDefined();
    expect(result.current).toEqual({ status: 'hidden' });
  });

  it('keeps loaded rows while the user is refetched', async () => {
    const { result } = await setupReady();
    act(() => useUserStore.setState({ currentUserStatus: 'loading' }));
    expect(result.current.status).toBe('ready');
  });
});

describe('applyEventToManagedList', () => {
  const key = managedEventsKey(VIEWER);
  const changes = {
    name: 'Saturday Inhouse',
    state: 'roll_call',
    scheduled_at: '2027-01-03T01:00:00Z',
    ends_at: '2027-01-03T05:00:00Z',
    signups_open_at: '2027-01-01T01:00:00Z',
    tournament: 89,
    signup_count: 15,
    confirmed_count: 2,
  } as const;

  function response(overrides: Partial<EventType> = {}): EventType {
    return {
      id: 42,
      ...changes,
      organization_name: 'Ignored',
      user_can_manage_event_staff: true,
      ...overrides,
    } as EventType;
  }

  function seeded(): { client: QueryClient; before: ManagedEvents } {
    const client = new QueryClient();
    const before = managedEvents({
      events: [managedEvent(), managedEvent({ id: 43 })],
    });
    client.setQueryData(key, before);
    return { client, before };
  }

  it('copies the shared fields into the row', () => {
    const { client, before } = seeded();
    applyEventToManagedList(client, VIEWER, response());
    expect(client.getQueryData(key)).toEqual({
      ...before,
      events: [managedEvent(changes), managedEvent({ id: 43 })],
    });
  });

  it('removes a completed event', () => {
    const { client, before } = seeded();
    applyEventToManagedList(client, VIEWER, response({ state: 'completed' }));
    expect(client.getQueryData(key)).toEqual({
      ...before,
      events: [managedEvent({ id: 43 })],
    });
  });

  it('ignores an event that is not listed', () => {
    const { client, before } = seeded();
    applyEventToManagedList(client, VIEWER, response({ id: 99 }));
    expect(client.getQueryData(key)).toBe(before);
  });

  it('leaves an empty cache empty', () => {
    const client = new QueryClient();
    applyEventToManagedList(client, VIEWER, response());
    expect(client.getQueryData(key)).toBeUndefined();
  });
});
