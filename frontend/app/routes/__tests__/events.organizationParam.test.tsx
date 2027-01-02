// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';

const api = vi.hoisted(() => ({
  getEvents: vi.fn(async () => []),
  getEventRepeaters: vi.fn(async () => []),
  fetchOrganization: vi.fn(async () => ({ pk: 7, name: 'Seven' })),
}));

vi.mock('~/root', () => ({ queryClient: {} }));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  ...api,
}));
vi.mock('~/components/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/organization')>()),
  useOrganizations: () => ({
    organizations: [{ pk: 7, name: 'Seven' }],
    isLoading: false,
  }),
}));

import EventsPage from '../events';

async function renderPage(organization: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const { container } = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/events?organization=${organization}`]}>
        <EventsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByText('No Events Found');
  return container;
}

const header = () => screen.getByRole('heading', { name: 'Events' });
const headerRow = () => header().parentElement!.parentElement!;

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({
    currentUser: { pk: 1, username: 'admin', is_superuser: true } as UserType,
  });
});

afterEach(() => {
  cleanup();
  useUserStore.getState().clearUser();
});

describe('EventsPage organization parameter', () => {
  it.each(['abc', '0', '-7', '7abc', '7.5', '99999999999999999999'])(
    'treats %s as no organization',
    async (value) => {
      await renderPage(value);

      expect(headerRow().textContent).toBe('Events0 total');
      expect(screen.queryByTestId('create-event-btn')).toBeNull();
      expect(screen.getByTestId('events-org-filter').textContent).toBe('All');
      expect(screen.getByTestId('events-filter-btn').textContent).toBe('');
      expect(api.fetchOrganization).not.toHaveBeenCalled();
      expect(api.getEvents).toHaveBeenCalledWith(
        expect.not.objectContaining({ organization: expect.anything() }),
      );
      expect(api.getEventRepeaters).toHaveBeenCalledWith(undefined);
    },
  );

  it('filters by a valid organization', async () => {
    await renderPage('7');

    await waitFor(() => expect(api.fetchOrganization).toHaveBeenCalledWith(7));
    expect(screen.getByTestId('create-event-btn')).toBeTruthy();
    expect(screen.getByTestId('events-org-filter').textContent).toBe('Seven');
    expect(screen.getByTestId('events-filter-btn').textContent).toBe('1');
    expect(api.getEvents).toHaveBeenCalledWith(
      expect.objectContaining({ organization: 7 }),
    );
    expect(api.getEventRepeaters).toHaveBeenCalledWith({ organization: 7 });
  });
});
