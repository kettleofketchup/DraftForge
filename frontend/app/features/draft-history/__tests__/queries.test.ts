// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { createElement, type ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  draftHistoryKeys,
  seedCheckpointFromPage,
  useDraftCheckpoint,
} from '../queries';
import { DraftHistoryPageSchema } from '../schemas';
import { recordedPool, resolveDisplayContext } from '../selection';
import { RUN_ID, checkpoint, detail, page } from './fixtures';

const axiosMock = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: axiosMock }));

const DRAFT = 9;
const cp = checkpoint(2);

let client: QueryClient;

const wrapper = ({ children }: { children: ReactNode }) =>
  createElement(QueryClientProvider, { client }, children);

function poolStatus(data: ReturnType<typeof useDraftCheckpoint>['data']) {
  const context = resolveDisplayContext({
    pin: {
      tournamentId: 5,
      draftId: DRAFT,
      runId: RUN_ID,
      pickNumber: 2,
      selection: { mode: 'pinned', checkpointId: cp.id },
    },
    tournamentId: 5,
    draftId: DRAFT,
    detail: data,
  });
  if (context.mode !== 'pinned') return context.mode;
  return recordedPool(context).status;
}

describe('checkpoint detail seeded from a page', () => {
  beforeEach(() => {
    axiosMock.get.mockReset();
    client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
  });

  it('shows the seeded summary as loading, then fetches the recorded players', async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    axiosMock.get.mockImplementation(async () => {
      await gate;
      return { data: detail(cp) };
    });
    const loaded = DraftHistoryPageSchema.parse(page([cp]));
    seedCheckpointFromPage(client, DRAFT, loaded, loaded.checkpoints[0]);

    const { result } = renderHook(() => useDraftCheckpoint(DRAFT, cp.id), {
      wrapper,
    });
    expect(result.current.data?.checkpoint.available_pool.status).toBe(
      'recorded_summary',
    );
    expect(poolStatus(result.current.data)).toBe('loading');
    await waitFor(() =>
      expect(axiosMock.get).toHaveBeenCalledWith(
        `/draft/${DRAFT}/checkpoints/${cp.id}/`,
      ),
    );

    release();
    await waitFor(() =>
      expect(result.current.data?.checkpoint.available_pool.status).toBe(
        'recorded',
      ),
    );
    expect(poolStatus(result.current.data)).toBe('recorded');
  });

  it('never replaces a fetched detail with a page summary', () => {
    const key = draftHistoryKeys.checkpoint(DRAFT, cp.id);
    client.setQueryData(key, detail(cp));
    const loaded = DraftHistoryPageSchema.parse(page([cp]));
    seedCheckpointFromPage(client, DRAFT, loaded, loaded.checkpoints[0]);
    expect(
      client.getQueryData<ReturnType<typeof detail>>(key)?.checkpoint
        .available_pool.status,
    ).toBe('recorded');
  });
});
