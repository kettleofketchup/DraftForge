// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { toast } from 'sonner';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import { apiTokenKeys } from '~/features/org-features';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import {
  archiveConnection,
  createConnection,
  getConnection,
  getConnectionRun,
  issueConnectionKey,
  listConnections,
  requestDestinationConsent,
  revokeConnectionKey,
  updateConnection,
} from '../connectionApi';
import {
  WriteOnlyCredential,
  splitCredential,
  useArchiveConnection,
  useConnection,
  useConnectionQueryHygiene,
  useConnectionRun,
  useConnections,
  useCreateConnection,
  useIssueConnectionKey,
  useRequestDestinationConsent,
  useRevokeConnectionKey,
  useUpdateConnection,
} from '../connectionQueries';
import { connectionKeys } from '../connectionQueryKeys';
import {
  RAW_KEY,
  apiConnection,
  browserStorageText,
  clearBrowserStorage,
  connectionRun,
} from './connectionFixtures';

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));

vi.mock('../connectionApi', () => ({
  archiveConnection: vi.fn(),
  createConnection: vi.fn(),
  getConnection: vi.fn(),
  getConnectionRun: vi.fn(),
  issueConnectionKey: vi.fn(),
  listConnectionDeliveries: vi.fn(),
  listConnectionRuns: vi.fn(),
  listConnections: vi.fn(),
  revokeConnectionKey: vi.fn(),
  requestDestinationConsent: vi.fn(),
  updateConnection: vi.fn(),
}));

vi.mock('~/store/userStore', () => ({
  useUserStore: (select: (state: unknown) => unknown) =>
    select({ currentUser: { pk: 9 } }),
}));

const ORG = 4;
const access = makeOrgFeatureAccess({
  viewerPk: 9,
  mmrSyncEnabled: true,
  canUseMmrSync: true,
  canUseApiTokens: true,
});

function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const invalid = (key: readonly unknown[]) =>
    client.getQueryState(key)?.isInvalidated ?? false;
  return { client, wrapper, invalid };
}

function cacheText(client: QueryClient): string {
  return JSON.stringify([
    client
      .getQueryCache()
      .getAll()
      .map((q) => [q.queryKey, q.state.data]),
    client
      .getMutationCache()
      .getAll()
      .map((m) => [m.state.data, m.state.variables, m.options.mutationKey]),
  ]);
}

afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
  clearBrowserStorage();
});

describe('connectionKeys', () => {
  it('scopes every key by org and viewer under the api-token feature', () => {
    expect(connectionKeys.list(ORG, 9).slice(0, 3)).toEqual(
      apiTokenKeys.all(ORG, 9),
    );
    expect(connectionKeys.detail(ORG, 9, 12)).not.toEqual(
      connectionKeys.detail(ORG, 10, 12),
    );
    expect(connectionKeys.run(ORG, 9, 12, 'r')).toEqual([
      ...connectionKeys.detail(ORG, 9, 12),
      'run',
      'r',
    ]);
  });
});

describe('connection queries', () => {
  it('does not fetch without api access', () => {
    const { wrapper } = setup();
    renderHook(() => useConnections(ORG, makeOrgFeatureAccess()), { wrapper });
    expect(listConnections).not.toHaveBeenCalled();
  });

  it('fetches the list with an abort signal for an admin with only promotion', async () => {
    vi.mocked(listConnections).mockResolvedValue([apiConnection()]);
    const { wrapper } = setup();
    const promotionOnly = makeOrgFeatureAccess({
      viewerPk: 9,
      promotionEnabled: true,
      canUseApiTokens: true,
    });
    const { result } = renderHook(() => useConnections(ORG, promotionOnly), {
      wrapper,
    });
    await waitFor(() => expect(result.current.data).toHaveLength(1));
    expect(listConnections).toHaveBeenCalledWith(ORG, expect.any(AbortSignal));
  });

  it('fetches one connection only when an id is given', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    const { wrapper } = setup();
    renderHook(() => useConnection(ORG, access, null), { wrapper });
    expect(getConnection).not.toHaveBeenCalled();
    const { result } = renderHook(() => useConnection(ORG, access, 12), {
      wrapper,
    });
    await waitFor(() => expect(result.current.data?.id).toBe(12));
  });
});

describe('connection mutations', () => {
  it('create seeds the detail and invalidates the list', async () => {
    vi.mocked(createConnection).mockResolvedValue(apiConnection());
    const { client, wrapper, invalid } = setup();
    client.setQueryData(connectionKeys.list(ORG, 9), []);
    const { result } = renderHook(() => useCreateConnection(ORG, access), {
      wrapper,
    });
    await act(() =>
      result.current.mutateAsync({ body: { name: 'Ratings service' } }),
    );
    expect(client.getQueryData(connectionKeys.detail(ORG, 9, 12))).toEqual(
      apiConnection(),
    );
    expect(invalid(connectionKeys.list(ORG, 9))).toBe(true);
  });

  it('update stores the saved row and invalidates the list', async () => {
    const saved = apiConnection({ config_version: 2, name: 'Renamed' });
    vi.mocked(updateConnection).mockResolvedValue(saved);
    const { client, wrapper, invalid } = setup();
    client.setQueryData(connectionKeys.list(ORG, 9), [apiConnection()]);
    const { result } = renderHook(() => useUpdateConnection(ORG, access), {
      wrapper,
    });
    await act(() =>
      result.current.mutateAsync({
        connectionId: 12,
        patch: { config_version: 1, name: 'Renamed' },
      }),
    );
    expect(client.getQueryData(connectionKeys.detail(ORG, 9, 12))).toEqual(
      saved,
    );
    expect(invalid(connectionKeys.list(ORG, 9))).toBe(true);
  });

  it('create and update send the credential but never keep it in variables', async () => {
    vi.mocked(createConnection).mockResolvedValue(apiConnection());
    vi.mocked(updateConnection).mockResolvedValue(apiConnection());
    const { client, wrapper } = setup();
    const create = renderHook(() => useCreateConnection(ORG, access), {
      wrapper,
    });
    const [body, credential] = splitCredential({
      name: 'Ratings service',
      outbound_credential: 'create-secret',
    });
    await act(() => create.result.current.mutateAsync({ body, credential }));
    expect(createConnection).toHaveBeenCalledWith(ORG, {
      name: 'Ratings service',
      outbound_credential: 'create-secret',
    });
    const update = renderHook(() => useUpdateConnection(ORG, access), {
      wrapper,
    });
    await act(() =>
      update.result.current.mutateAsync({
        connectionId: 12,
        patch: { config_version: 1 },
        credential: new WriteOnlyCredential('update-secret'),
      }),
    );
    expect(updateConnection).toHaveBeenCalledWith(ORG, 12, {
      config_version: 1,
      outbound_credential: 'update-secret',
    });
    const text = cacheText(client);
    expect(text).not.toContain('create-secret');
    expect(text).not.toContain('update-secret');
    for (const mutation of client.getMutationCache().getAll()) {
      const vars = mutation.state.variables as { credential?: unknown };
      if (vars.credential instanceof WriteOnlyCredential) {
        expect(vars.credential.take()).toBeNull();
      }
    }
    expect(browserStorageText()).not.toMatch(/(create|update)-secret/);
  });

  it('archive and revoke store the returned row and refresh legacy tokens', async () => {
    vi.mocked(archiveConnection).mockResolvedValue(
      apiConnection({ archived_at: '2026-11-21T00:00:00Z' }),
    );
    vi.mocked(revokeConnectionKey).mockResolvedValue(apiConnection());
    const { client, wrapper, invalid } = setup();
    client.setQueryData(apiTokenKeys.tokens(ORG, 9), []);
    const archive = renderHook(() => useArchiveConnection(ORG, access), {
      wrapper,
    });
    await act(() => archive.result.current.mutateAsync(12));
    expect(
      client.getQueryData<{ archived_at: string | null }>(
        connectionKeys.detail(ORG, 9, 12),
      )?.archived_at,
    ).not.toBeNull();
    expect(invalid(apiTokenKeys.tokens(ORG, 9))).toBe(true);
    const revoke = renderHook(() => useRevokeConnectionKey(ORG, access), {
      wrapper,
    });
    await act(() => revoke.result.current.mutateAsync(12));
    expect(revokeConnectionKey).toHaveBeenCalledWith(ORG, 12);
  });

  it('issue passes the secret to the callback and keeps it out of every cache', async () => {
    vi.mocked(issueConnectionKey).mockImplementation(
      async (_org, _id, _opts, onSecret) => {
        onSecret({ id: 31, prefix: 'feedbeef', token: RAW_KEY });
        return apiConnection({ inbound_enabled: true });
      },
    );
    const { client, wrapper, invalid } = setup();
    client.setQueryData(connectionKeys.list(ORG, 9), [apiConnection()]);
    const onSecret = vi.fn();
    const { result } = renderHook(
      () => useIssueConnectionKey(ORG, access, onSecret),
      { wrapper },
    );
    await act(() =>
      result.current.mutateAsync({ connectionId: 12, rotate: false }),
    );
    expect(onSecret).toHaveBeenCalledWith(
      expect.objectContaining({ token: RAW_KEY }),
    );
    expect(cacheText(client)).not.toContain(RAW_KEY);
    expect(browserStorageText()).not.toContain(RAW_KEY);
    expect(invalid(connectionKeys.list(ORG, 9))).toBe(true);
  });
});

describe('useConnectionQueryHygiene', () => {
  it('cancels and removes the old viewer scope when the viewer changes', () => {
    const { client, wrapper } = setup();
    client.setQueryData(connectionKeys.list(ORG, 9), [apiConnection()]);
    const { rerender } = renderHook(
      ({ a }) => useConnectionQueryHygiene(ORG, a),
      { wrapper, initialProps: { a: access } },
    );
    rerender({ a: makeOrgFeatureAccess({ ...access, viewerPk: 10 }) });
    expect(client.getQueryData(connectionKeys.list(ORG, 9))).toBeUndefined();
  });

  it('removes restricted queries when access is lost', () => {
    const { client, wrapper } = setup();
    const { rerender } = renderHook(
      ({ a }) => useConnectionQueryHygiene(ORG, a),
      { wrapper, initialProps: { a: access } },
    );
    client.setQueryData(connectionKeys.detail(ORG, 9, 12), apiConnection());
    rerender({
      a: makeOrgFeatureAccess({ ...access, canUseApiTokens: false }),
    });
    expect(
      client.getQueryData(connectionKeys.detail(ORG, 9, 12)),
    ).toBeUndefined();
  });

  it('removes the old org scope when the org changes', () => {
    const { client, wrapper } = setup();
    client.setQueryData(connectionKeys.list(ORG, 9), [apiConnection()]);
    const { rerender } = renderHook(
      ({ org }) => useConnectionQueryHygiene(org, access),
      { wrapper, initialProps: { org: ORG } },
    );
    rerender({ org: ORG + 1 });
    expect(client.getQueryData(connectionKeys.list(ORG, 9))).toBeUndefined();
  });
});

function pendingConnection(expiresIn = 15000) {
  const row = apiConnection();
  row.destination_consent.capabilities.mmr_pull.state = 'pending';
  row.destination_consent.challenge = {
    state: 'delivered',
    capabilities: ['mmr_pull'],
    sent_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + expiresIn).toISOString(),
    next_allowed_at: null,
    delivery_reason: null,
  };
  return row;
}

async function tick(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

describe('destination consent mutation', () => {
  it('reports fixed refusal copy instead of raw server detail and leaves the cache unchanged', async () => {
    const { client, wrapper } = setup();
    client.setQueryData(connectionKeys.detail(ORG, 9, 12), apiConnection());
    vi.mocked(requestDestinationConsent).mockRejectedValue({
      response: {
        data: {
          code: 'consent_origin_limited',
          detail: 'server-internal-text',
        },
      },
    });
    const { result } = renderHook(() => useRequestDestinationConsent(ORG, 12), {
      wrapper,
    });
    await act(async () => {
      await expect(
        result.current.mutateAsync({
          config_version: 1,
          capabilities: ['mmr_pull'],
        }),
      ).rejects.toBeDefined();
    });
    expect(toast.error).toHaveBeenCalledWith(
      expect.stringContaining('destination'),
    );
    expect(JSON.stringify(vi.mocked(toast.error).mock.calls)).not.toContain(
      'server-internal-text',
    );
    expect(client.getQueryData(connectionKeys.detail(ORG, 9, 12))).toEqual(
      apiConnection(),
    );
  });

  it.each([
    { response: { data: { detail: 'secret-server-detail' } } },
    {
      response: {
        data: { code: 'secret-unknown-code', detail: 'secret-server-detail' },
      },
    },
  ])(
    'never renders arbitrary consent refusal data in a toast',
    async (error) => {
      const { wrapper } = setup();
      vi.mocked(requestDestinationConsent).mockRejectedValue(error);
      const { result } = renderHook(
        () => useRequestDestinationConsent(ORG, 12),
        { wrapper },
      );
      await act(async () => {
        await expect(
          result.current.mutateAsync({
            config_version: 1,
            capabilities: ['mmr_pull'],
          }),
        ).rejects.toBeDefined();
      });
      expect(toast.error).toHaveBeenCalledWith(
        'Could not request destination consent. Reload and try again.',
      );
      expect(JSON.stringify(vi.mocked(toast.error).mock.calls)).not.toContain(
        'secret-',
      );
    },
  );

  it('retains contract failures as ZodError and never caches their payload', async () => {
    const { client, wrapper } = setup();
    const err = new ZodError([]);
    vi.mocked(requestDestinationConsent).mockRejectedValue(err);
    const { result } = renderHook(() => useRequestDestinationConsent(ORG, 12), {
      wrapper,
    });
    await act(async () => {
      await expect(
        result.current.mutateAsync({
          config_version: 1,
          capabilities: ['mmr_pull'],
        }),
      ).rejects.toBe(err);
    });
    expect(
      client.getQueryData(connectionKeys.detail(ORG, 9, 12)),
    ).toBeUndefined();
    expect(toast.error).toHaveBeenCalledWith(
      expect.stringContaining('response'),
    );
  });

  it('updates viewer detail and only the matching list row', async () => {
    const { client, wrapper } = setup();
    const other = apiConnection({ id: 13 });
    const pending = pendingConnection();
    client.setQueryData(connectionKeys.list(ORG, 9), [apiConnection(), other]);
    client.setQueryData(connectionKeys.list(ORG, 10), [apiConnection()]);
    vi.mocked(requestDestinationConsent).mockResolvedValue(pending);
    const { result } = renderHook(() => useRequestDestinationConsent(ORG, 12), {
      wrapper,
    });
    const body = {
      config_version: 1,
      capabilities: ['mmr_pull'] as ['mmr_pull'],
    };
    await act(() => result.current.mutateAsync(body));
    expect(requestDestinationConsent).toHaveBeenCalledWith(ORG, 12, body);
    expect(client.getQueryData(connectionKeys.detail(ORG, 9, 12))).toEqual(
      pending,
    );
    expect(client.getQueryData(connectionKeys.list(ORG, 9))).toEqual([
      pending,
      other,
    ]);
    expect(client.getQueryData(connectionKeys.list(ORG, 10))).toEqual([
      apiConnection(),
    ]);
  });
});

describe('bounded consent polling', () => {
  it('polls mounted pending detail every five seconds, then stops exactly at expiry', async () => {
    vi.useFakeTimers();
    vi.mocked(getConnection).mockResolvedValue(pendingConnection());
    const { wrapper } = setup();
    const { unmount } = renderHook(() => useConnection(ORG, access, 12), {
      wrapper,
    });
    await tick(0);
    expect(getConnection).toHaveBeenCalledTimes(1);
    await tick(4999);
    expect(getConnection).toHaveBeenCalledTimes(1);
    await tick(1);
    expect(getConnection).toHaveBeenCalledTimes(2);
    await tick(5000);
    expect(getConnection).toHaveBeenCalledTimes(3);
    await tick(20000);
    expect(getConnection).toHaveBeenCalledTimes(3);
    unmount();
  });

  it.each(['granted', 'revoked'] as const)(
    'stops after %s is observed',
    async (state) => {
      vi.useFakeTimers();
      const finished = pendingConnection();
      finished.destination_consent.capabilities.mmr_pull.state = state;
      finished.destination_consent.capabilities.mmr_pull.reason =
        state === 'revoked' ? 'withdrawn' : null;
      finished.destination_consent.challenge = null;
      vi.mocked(getConnection)
        .mockResolvedValueOnce(pendingConnection())
        .mockResolvedValue(finished);
      const { wrapper } = setup();
      const { unmount } = renderHook(() => useConnection(ORG, access, 12), {
        wrapper,
      });
      await tick(0);
      await tick(5000);
      expect(getConnection).toHaveBeenCalledTimes(2);
      await tick(20000);
      expect(getConnection).toHaveBeenCalledTimes(2);
      unmount();
    },
  );

  it.each(['expired', 'missing', 'missing_expiry', 'terminal'] as const)(
    'does not poll a %s challenge',
    async (kind) => {
      vi.useFakeTimers();
      const row = pendingConnection(kind === 'expired' ? 0 : 15000);
      if (kind === 'missing') row.destination_consent.challenge = null;
      if (kind === 'missing_expiry')
        row.destination_consent.challenge!.expires_at = null;
      if (kind === 'terminal')
        row.destination_consent.challenge!.state = 'exhausted';
      vi.mocked(getConnection).mockResolvedValue(row);
      const { wrapper } = setup();
      const { unmount } = renderHook(() => useConnection(ORG, access, 12), {
        wrapper,
      });
      await tick(0);
      await tick(20000);
      expect(getConnection).toHaveBeenCalledTimes(1);
      unmount();
    },
  );

  it('stops when unmounted or disabled but keeps independent active-run polling', async () => {
    vi.useFakeTimers();
    vi.mocked(getConnection).mockResolvedValue(pendingConnection(5000));
    vi.mocked(getConnectionRun).mockResolvedValue(
      connectionRun({ state: 'running' }),
    );
    const { wrapper } = setup();
    const detail = renderHook(
      ({ enabled }) => useConnection(ORG, access, 12, enabled),
      { wrapper, initialProps: { enabled: true } },
    );
    const run = renderHook(() => useConnectionRun(ORG, access, 12, 'run-1'), {
      wrapper,
    });
    await tick(0);
    detail.rerender({ enabled: false });
    await tick(10000);
    expect(getConnection).toHaveBeenCalledTimes(1);
    expect(getConnectionRun).toHaveBeenCalledTimes(6);
    detail.unmount();
    run.unmount();
    await tick(10000);
    expect(getConnectionRun).toHaveBeenCalledTimes(6);
  });
});
