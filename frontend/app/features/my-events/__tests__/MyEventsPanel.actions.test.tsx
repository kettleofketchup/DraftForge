// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, type AxiosResponse } from 'axios';
import { MemoryRouter, useLocation } from 'react-router';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  completeEvent,
  openSignups,
  startRollCall,
} from '~/components/api/api';
import type { EventType } from '~/components/events/schemas';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { getManagedEvents } from '../api';
import { MyEventsPanel } from '../MyEventsPanel';
import { managedEventsKey } from '../queries';
import type { ManagedEvent } from '../schemas';
import { managedEvent, managedEvents } from './fixtures';

vi.mock('../api', () => ({ getManagedEvents: vi.fn() }));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  openSignups: vi.fn(),
  startRollCall: vi.fn(),
  completeEvent: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const VIEWER = 1091;
const fetchMock = vi.mocked(getManagedEvents);
const openMock = vi.mocked(openSignups);
const startMock = vi.mocked(startRollCall);
const completeMock = vi.mocked(completeEvent);

const upcoming = managedEvent({ state: 'upcoming' });
const signupsOpen = managedEvent({ state: 'signups_open' });
const completable = managedEvent({
  state: 'in_progress',
  user_can_manage_event_staff: true,
});
const other = managedEvent({ id: 43, name: 'Winter Cup' });

function httpError(status: number, data?: unknown): AxiosError {
  return new AxiosError('failed', undefined, undefined, undefined, {
    status,
    data,
  } as AxiosResponse);
}

function response(event: ManagedEvent, state: string): EventType {
  return { ...event, state } as unknown as EventType;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function Location() {
  return <output data-testid="location">{useLocation().pathname}</output>;
}

async function renderPanel(...events: ManagedEvent[]) {
  fetchMock.mockResolvedValue(managedEvents({ events }));
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retryDelay: 0 } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MyEventsPanel />
        <Location />
        <button type="button">Outside</button>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByTestId('my-events-panel');
  fetchMock.mockClear();
  return {
    refetchTo: (...next: ManagedEvent[]) =>
      act(async () => {
        client.setQueryData(
          managedEventsKey(VIEWER),
          managedEvents({ events: next }),
        );
        // Query notifies its observers on a timer.
        await new Promise((resolve) => setTimeout(resolve, 20));
      }),
  };
}

const nextStep = (id = 42) => screen.getByTestId(`my-events-next-${id}`);
const settleTimers = () =>
  act(() => new Promise((resolve) => setTimeout(resolve, 20)));

beforeEach(() => {
  vi.resetAllMocks();
  useUserStore.setState({
    currentUser: {
      pk: VIEWER,
      username: 'organizer',
      staff_organization_ids: [7],
    } as UserType,
    currentUserStatus: 'resolved',
  });
});

afterEach(cleanup);

describe('next step', () => {
  it.each([
    ['Open Signups', upcoming, 'button'],
    ['Start Roll Call', signupsOpen, 'button'],
    ['Open Roll Call', managedEvent({ state: 'roll_call' }), 'link'],
    ['Complete', completable, 'button'],
    ['Open Tournament', managedEvent({ state: 'in_progress' }), 'link'],
  ] as const)('names the event in %s', async (label, event, role) => {
    await renderPanel(event);
    const control = screen.getByRole(role, {
      name: `${label} for Friday Inhouse`,
    });
    expect(control).toBe(nextStep());
    expect(control).toHaveTextContent(new RegExp(`^${label}$`));
  });

  it.each([
    ['roll call', managedEvent({ state: 'roll_call' }), '/rollcall/42'],
    ['tournament', managedEvent({ state: 'in_progress' }), '/tournament/88'],
  ] as const)('links to the %s', async (_, event, href) => {
    await renderPanel(event);
    expect(nextStep()).toHaveAttribute('href', href);
  });

  it('has no control without permission or a tournament', async () => {
    await renderPanel(managedEvent({ state: 'in_progress', tournament: null }));
    expect(screen.queryByTestId('my-events-next-42')).toBeNull();
  });

  it('announces a dialog only when it opens one', async () => {
    await renderPanel(upcoming, other);
    expect(nextStep()).not.toHaveAttribute('aria-haspopup');
    expect(nextStep(43)).toHaveAttribute('aria-haspopup', 'dialog');
  });
});

describe('Open Signups', () => {
  it('opens at once and moves on even when the refetch fails', async () => {
    await renderPanel(upcoming);
    fetchMock.mockRejectedValue(httpError(500));
    openMock.mockResolvedValue(response(upcoming, 'signups_open'));
    const button = nextStep();

    await userEvent.click(button);

    await waitFor(() => expect(button).toHaveTextContent('Start Roll Call'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    await settleTimers();
    expect(openMock).toHaveBeenCalledExactlyOnceWith(42);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(toast.success).toHaveBeenCalledExactlyOnceWith('Signups opened');
    expect(nextStep()).toBe(button);
    expect(button).toHaveTextContent('Start Roll Call');
    expect(button).toHaveFocus();
  });

  it('sends one request for two presses in the same tick', async () => {
    await renderPanel(upcoming);
    const request = deferred<EventType>();
    openMock.mockReturnValue(request.promise);
    const button = nextStep();

    act(() => {
      button.click();
      button.click();
    });
    await waitFor(() => expect(openMock).toHaveBeenCalled());
    await settleTimers();

    expect(openMock).toHaveBeenCalledTimes(1);
    await act(async () => request.resolve(response(upcoming, 'signups_open')));
  });

  it('ignores presses but keeps focus while the request runs', async () => {
    await renderPanel(upcoming);
    const request = deferred<EventType>();
    openMock.mockReturnValue(request.promise);
    const button = nextStep();

    await userEvent.click(button);
    await waitFor(() =>
      expect(button).toHaveAttribute('aria-disabled', 'true'),
    );
    await userEvent.click(button);

    expect(openMock).toHaveBeenCalledTimes(1);
    expect(button).toBeEnabled();
    expect(button).toHaveFocus();
    await act(async () => request.resolve(response(upcoming, 'signups_open')));
    await waitFor(() =>
      expect(button).not.toHaveAttribute('aria-disabled', 'true'),
    );
  });

  it('is described by the automatic opening time', async () => {
    await renderPanel(
      managedEvent({
        state: 'upcoming',
        signups_open_at: new Date(Date.now() + 86_400_000).toISOString(),
      }),
    );
    expect(nextStep()).toHaveAccessibleDescription(
      /^Signups open automatically /,
    );
  });

  it('has no description without an opening time', async () => {
    await renderPanel(upcoming);
    expect(nextStep()).not.toHaveAttribute('aria-describedby');
  });

  it.each([
    ['the API message', { error: 'Not upcoming' }, 'Not upcoming'],
    ['a fallback', undefined, 'Failed to open signups'],
  ])('shows %s and refetches on failure', async (_, data, message) => {
    await renderPanel(upcoming);
    openMock.mockRejectedValue(httpError(400, data));

    await userEvent.click(nextStep());

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledExactlyOnceWith(message),
    );
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(nextStep()).not.toHaveAttribute('aria-disabled', 'true');
  });
});

describe('Start Roll Call', () => {
  it('asks first, then goes to the roll call page', async () => {
    await renderPanel(signupsOpen);
    startMock.mockResolvedValue(response(signupsOpen, 'roll_call'));

    await userEvent.click(nextStep());
    const dialog = screen.getByRole('alertdialog');
    expect(dialog).toHaveTextContent('Friday Inhouse');
    expect(startMock).not.toHaveBeenCalled();
    await userEvent.click(screen.getByTestId('event-rollcall-dialog-confirm'));

    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/rollcall/42'),
    );
    expect(startMock).toHaveBeenCalledExactlyOnceWith(42);
  });

  it('updates the row even when the refetch fails', async () => {
    await renderPanel(signupsOpen);
    fetchMock.mockRejectedValue(httpError(500));
    startMock.mockResolvedValue(response(signupsOpen, 'roll_call'));

    await userEvent.click(nextStep());
    await userEvent.click(screen.getByTestId('event-rollcall-dialog-confirm'));

    await waitFor(() => expect(nextStep()).toHaveTextContent('Open Roll Call'));
  });

  it('returns focus to the opener on Cancel', async () => {
    await renderPanel(signupsOpen, other);
    await userEvent.click(nextStep());
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(nextStep()).toHaveFocus());
    expect(startMock).not.toHaveBeenCalled();
  });
});

describe('Complete', () => {
  it.each([
    [true, 'points are awarded'],
    [false, null],
  ])('mentions points only when awarded (%s)', async (awards, note) => {
    await renderPanel({ ...completable, completion_awards_points: awards });
    await userEvent.click(nextStep());
    const dialog = screen.getByRole('alertdialog');
    expect(dialog).toHaveTextContent('Mark "Friday Inhouse" as completed?');
    if (note) expect(dialog).toHaveTextContent(note);
    else expect(dialog).not.toHaveTextContent('points');
  });

  it('removes the row and focuses the heading, even when the refetch fails', async () => {
    await renderPanel(completable, other);
    fetchMock.mockRejectedValue(httpError(500));
    completeMock.mockResolvedValue(response(completable, 'completed'));

    await userEvent.click(nextStep());
    await userEvent.click(screen.getByTestId('event-complete-dialog-confirm'));

    await waitFor(() =>
      expect(screen.queryByTestId('my-events-row-42')).toBeNull(),
    );
    await waitFor(() =>
      expect(screen.getByTestId('my-events-heading')).toHaveFocus(),
    );
    expect(completeMock).toHaveBeenCalledExactlyOnceWith(42);
    expect(screen.getByTestId('my-events-row-43')).toBeVisible();
  });
});

describe('confirmations', () => {
  const cases = [
    {
      name: 'roll call',
      event: signupsOpen,
      mock: startMock,
      confirm: 'event-rollcall-dialog-confirm',
      message: 'Failed to start roll call',
      done: 'roll_call',
    },
    {
      name: 'complete',
      event: completable,
      mock: completeMock,
      confirm: 'event-complete-dialog-confirm',
      message: 'Already moved on',
      done: 'completed',
    },
  ];

  it.each(cases)(
    'closes and refetches when $name is refused',
    async ({ event, mock, confirm, message }) => {
      await renderPanel(event);
      mock.mockRejectedValue(httpError(400, { error: 'Already moved on' }));

      await userEvent.click(nextStep());
      await userEvent.click(screen.getByTestId(confirm));

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledExactlyOnceWith(message),
      );
      await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(nextStep()).toHaveFocus());
    },
  );

  it.each(cases)(
    'keeps the $name dialog open and sends one request while it runs',
    async ({ event, mock, confirm, done }) => {
      await renderPanel(event);
      const request = deferred<EventType>();
      mock.mockReturnValue(request.promise);

      await userEvent.click(nextStep());
      const button = screen.getByTestId(confirm);
      await userEvent.click(button);
      await waitFor(() => expect(button).toBeDisabled());
      fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' });

      expect(screen.getByRole('alertdialog')).toBeVisible();
      await act(async () => request.resolve(response(event, done)));
      await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
      expect(mock).toHaveBeenCalledTimes(1);
    },
  );

  it('outlives its row, then focuses the heading', async () => {
    const { refetchTo } = await renderPanel(signupsOpen, other);
    await userEvent.click(nextStep());
    await refetchTo(other);

    const dialog = screen.getByRole('alertdialog');
    expect(screen.queryByTestId('my-events-row-42')).toBeNull();
    expect(dialog).toHaveTextContent('Friday Inhouse');
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Cancel' }),
    );
    await waitFor(() =>
      expect(screen.getByTestId('my-events-heading')).toHaveFocus(),
    );
  });

  it('stays open while the current user is reloaded', async () => {
    await renderPanel(signupsOpen);
    await userEvent.click(nextStep());
    const dialog = screen.getByRole('alertdialog');
    act(() => useUserStore.setState({ currentUserStatus: 'loading' }));
    expect(screen.getByRole('alertdialog')).toBe(dialog);
  });
});

describe('focus after a refetch', () => {
  it('stays on the same event when rows are reordered', async () => {
    const { refetchTo } = await renderPanel(signupsOpen, other);
    const button = nextStep();
    act(() => button.focus());
    await refetchTo(other, signupsOpen);
    expect(
      screen.getAllByRole('listitem').map((row) => row.dataset.testid),
    ).toEqual(['my-events-row-43', 'my-events-row-42']);
    expect(nextStep()).toBe(button);
    expect(button).toHaveFocus();
  });

  it('follows the row when its button becomes a link', async () => {
    const { refetchTo } = await renderPanel(signupsOpen);
    act(() => nextStep().focus());
    await refetchTo(managedEvent({ state: 'roll_call' }));
    await waitFor(() => expect(nextStep()).toHaveFocus());
    expect(nextStep()).toHaveTextContent('Open Roll Call');
  });

  it('goes to the heading when the focused row is gone', async () => {
    const { refetchTo } = await renderPanel(signupsOpen, other);
    act(() => nextStep().focus());
    await refetchTo(other);
    await waitFor(() =>
      expect(screen.getByTestId('my-events-heading')).toHaveFocus(),
    );
  });

  it.each([
    ['outside the panel', () => document.body],
    [
      'on plain text in the panel',
      () => screen.getByText('14 signups / 0 confirmed'),
    ],
  ])('is left alone after a press %s', async (_, target) => {
    const { refetchTo } = await renderPanel(signupsOpen);
    act(() => nextStep().focus());
    await userEvent.click(target());
    expect(document.body).toHaveFocus();
    await refetchTo();
    await settleTimers();
    expect(document.body).toHaveFocus();
  });

  it('is left alone once it moved outside the panel', async () => {
    const { refetchTo } = await renderPanel(signupsOpen);
    const outside = screen.getByRole('button', { name: 'Outside' });
    act(() => nextStep().focus());
    act(() => outside.focus());
    act(() => outside.blur());
    await refetchTo();
    await settleTimers();
    expect(document.body).toHaveFocus();
  });
});
