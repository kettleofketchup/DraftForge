// @vitest-environment jsdom
import {
  focusManager,
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ getHeroDraft: vi.fn(), logError: vi.fn() }));

vi.mock('~/components/herodraft/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/herodraft/api')>()),
  getHeroDraft: h.getHeroDraft,
}));
vi.mock('~/components/herodraft/HeroDraftModal', () => ({
  HeroDraftModal: ({ draftId, open }: { draftId: number; open: boolean }) =>
    open ? <div data-testid="modal">{draftId}</div> : null,
}));
vi.mock('~/lib/logger', () => ({
  getLogger: () => ({
    debug: vi.fn(),
    info: vi.fn(),
    warn: vi.fn(),
    error: h.logError,
  }),
}));

import { HeroDraftPage } from '../HeroDraftPage';

const draft = { id: 7, state: 'drafting', organization_pk: 3 };
let client: QueryClient;

const renderPage = () =>
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/herodraft/7']}>
        <Routes>
          <Route path="/herodraft/:id" element={<HeroDraftPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );

beforeEach(() => {
  h.getHeroDraft.mockReset();
  h.logError.mockReset();
  // The app's defaults, always stale: the page must opt out of retry and focus itself.
  client = new QueryClient({
    defaultOptions: {
      queries: { staleTime: 0, refetchOnWindowFocus: true, retry: 1 },
    },
  });
});
afterEach(() => {
  focusManager.setFocused(undefined);
  client.clear();
});

it('shows loading, then the modal, with one request per visit', async () => {
  let resolve!: (value: unknown) => void;
  h.getHeroDraft.mockReturnValue(new Promise((r) => (resolve = r)));
  renderPage();
  expect(screen.getByTestId('herodraft-loading')).toBeTruthy();
  await act(async () => resolve(draft));
  expect((await screen.findByTestId('modal')).textContent).toBe('7');
  expect(h.getHeroDraft).toHaveBeenCalledTimes(1);
  expect(h.getHeroDraft).toHaveBeenCalledWith(7);
  expect(client.getQueryData(['herodraft', 7])).toEqual(draft);
});

it('shows and logs an error when there is no data, without a retry', async () => {
  h.getHeroDraft.mockRejectedValue(new TypeError('boom'));
  renderPage();
  expect(await screen.findByText('Failed to load hero draft')).toBeTruthy();
  expect(screen.queryByTestId('modal')).toBeNull();
  expect(h.getHeroDraft).toHaveBeenCalledTimes(1);
  expect(h.logError).toHaveBeenCalledTimes(1);
  expect(h.logError).toHaveBeenCalledWith('herodraft_fetch_failed', {
    draft_id: 7,
    error: 'TypeError',
  });
});

it('keeps the modal open when a refetch fails', async () => {
  h.getHeroDraft.mockResolvedValueOnce(draft);
  renderPage();
  const modal = await screen.findByTestId('modal');
  h.getHeroDraft.mockRejectedValue(new Error('boom'));
  await act(() => client.refetchQueries({ queryKey: ['herodraft', 7] }));
  await waitFor(() =>
    expect(client.getQueryState(['herodraft', 7])?.status).toBe('error'),
  );
  expect(screen.getByTestId('modal')).toBe(modal);
  expect(screen.queryByText('Failed to load hero draft')).toBeNull();
  await waitFor(() => expect(h.logError).toHaveBeenCalledTimes(1));
});

it('does not refetch when the window gains focus', async () => {
  h.getHeroDraft.mockResolvedValue(draft);
  renderPage();
  await screen.findByTestId('modal');
  await act(async () => {
    focusManager.setFocused(false);
    focusManager.setFocused(true);
  });
  expect(h.getHeroDraft).toHaveBeenCalledTimes(1);
});
