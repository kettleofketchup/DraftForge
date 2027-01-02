// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';

type CreateModule = typeof import('~/components/events/CreateEventModal');

const VIEWER = 1021;

const api = vi.hoisted(() => ({
  getEvents: vi.fn(async () => []),
  getEventRepeaters: vi.fn(async () => []),
  fetchOrganization: vi.fn(),
}));

vi.mock('~/root', () => ({ queryClient: {} }));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  ...api,
}));
vi.mock('~/components/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/organization')>()),
  useOrganizations: () => ({ organizations: [], isLoading: false }),
}));
vi.mock('~/components/events/CreateEventModal', () => {
  const CreateEventModal: CreateModule['CreateEventModal'] = (props) => (
    <div role="dialog" data-testid="create-form">
      Organization {props.organizationId}
      <button type="button" onClick={() => props.onOpenChange(false)}>
        Close form
      </button>
    </div>
  );
  return { CreateEventModal };
});

import EventsPage from '../events';

function renderPage(url: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <EventsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useUserStore.setState({
    currentUser: { pk: VIEWER, username: 'staff' } as UserType,
  });
});

afterEach(() => {
  cleanup();
  useUserStore.getState().clearUser();
});

describe('EventsPage Create Event', () => {
  it('opens the create form for the selected organization', async () => {
    api.fetchOrganization.mockResolvedValue({ pk: 7, staff_ids: [VIEWER] });
    renderPage('/events?organization=7');

    const button = await screen.findByTestId('create-event-btn');
    expect(screen.queryByTestId('create-form')).toBeNull();
    await userEvent.click(button);
    expect((await screen.findByTestId('create-form')).textContent).toContain(
      'Organization 7',
    );

    await userEvent.click(screen.getByText('Close form'));
    await waitFor(() => expect(screen.queryByTestId('create-form')).toBeNull());
  });

  it('offers no create button to a non-staff viewer', async () => {
    api.fetchOrganization.mockResolvedValue({ pk: 7, staff_ids: [] });
    renderPage('/events?organization=7');

    await waitFor(() => expect(api.fetchOrganization).toHaveBeenCalled());
    await screen.findByText('No Events Found');
    expect(screen.queryByTestId('create-event-btn')).toBeNull();
  });
});
