// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { toast } from 'sonner';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { getEvent } from '~/components/api/api';
import { baseEvent } from '~/components/events/__tests__/readyCheckModalFixtures';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { getManagedEvents } from '../api';
import { MyEventsPanel } from '../MyEventsPanel';
import { managedEvents } from './fixtures';

const network = vi.hoisted(() => ({ down: true }));

vi.mock('~/components/events/EditEventModal', () => {
  if (network.down) throw new Error('chunk failed');
  return { EditEventModal: () => <div data-testid="edit-form" /> };
});
vi.mock('~/components/events/CreateEventModal', () => {
  if (network.down) throw new Error('chunk failed');
  return { CreateEventModal: () => <div data-testid="create-form" /> };
});
vi.mock('../api', () => ({ getManagedEvents: vi.fn() }));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getEvent: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const unhandled = vi.fn();

beforeEach(() => {
  vi.resetAllMocks();
  network.down = true;
  // React logs errors that a boundary catches.
  vi.spyOn(console, 'error').mockImplementation(() => {});
  process.on('unhandledRejection', unhandled);
  useUserStore.setState({
    currentUser: { pk: 1091, staff_organization_ids: [7] } as UserType,
    currentUserStatus: 'resolved',
  });
  vi.mocked(getEvent).mockResolvedValue({
    ...baseEvent,
    id: 42,
  } as unknown as Awaited<ReturnType<typeof getEvent>>);
});

afterEach(() => {
  process.off('unhandledRejection', unhandled);
  vi.restoreAllMocks();
  cleanup();
});

it.each([
  ['edit', 'my-events-edit-42', managedEvents()],
  ['create', 'my-events-create', managedEvents({ events: [] })],
])(
  'contains a failed load of the %s form and retries on the next press',
  async (form, opener, data) => {
    vi.mocked(getManagedEvents).mockResolvedValue(data);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <MyEventsPanel />
          <p>Marketing</p>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const button = await screen.findByTestId(opener);

    await userEvent.click(button);
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(toast.error).toHaveBeenCalledExactlyOnceWith(
      "Couldn't open the form. Try again.",
    );
    expect(unhandled).not.toHaveBeenCalled();
    expect(screen.getByText('Marketing')).toBeVisible();
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).toHaveFocus();

    network.down = false;
    await userEvent.click(button);
    expect(await screen.findByTestId(`${form}-form`)).toBeVisible();
    expect(toast.error).toHaveBeenCalledTimes(1);
  },
);
