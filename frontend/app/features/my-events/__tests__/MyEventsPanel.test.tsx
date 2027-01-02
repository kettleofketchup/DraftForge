// @vitest-environment jsdom
import {
  QueryClient,
  QueryClientProvider,
  type QueryKey,
} from '@tanstack/react-query';
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, type AxiosResponse } from 'axios';
import type { ReactElement } from 'react';
import { renderToString } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import HomePage from '~/pages/home/home';
import { useUserStore } from '~/store/userStore';
import { getManagedEvents } from '../api';
import { MyEventsPanel } from '../MyEventsPanel';
import { managedEventsKey } from '../queries';
import type { ManagedEvent, ManagedEvents } from '../schemas';
import { managedEvent, managedEvents } from './fixtures';

vi.mock('../api', () => ({ getManagedEvents: vi.fn() }));

const VIEWER = 1091;
const DATE_FORMAT: Intl.DateTimeFormatOptions = {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
};
const fetchMock = vi.mocked(getManagedEvents);

function setUser(user: Partial<UserType>): void {
  useUserStore.setState({
    currentUser: user as UserType,
    currentUserStatus: 'resolved',
  });
}

function httpError(status: number): AxiosError {
  return new AxiosError('failed', undefined, undefined, undefined, {
    status,
  } as AxiosResponse);
}

function deferred() {
  let resolve!: (data: ManagedEvents) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<ManagedEvents>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function inProviders(ui: ReactElement, seed?: [QueryKey, unknown]) {
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retryDelay: 0 } },
  });
  if (seed) client.setQueryData(...seed);
  return {
    client,
    page: (
      <QueryClientProvider client={client}>
        <MemoryRouter>{ui}</MemoryRouter>
      </QueryClientProvider>
    ),
  };
}

async function renderRows(data: Partial<ManagedEvents> = {}) {
  fetchMock.mockResolvedValue(managedEvents(data));
  const { page } = inProviders(<MyEventsPanel />);
  render(page);
  return screen.findByTestId('my-events-panel');
}

async function renderRow(overrides: Partial<ManagedEvent> = {}) {
  await renderRows({ events: [managedEvent(overrides)] });
  return screen.getByTestId('my-events-row-42');
}

async function renderFailed(): Promise<HTMLElement> {
  fetchMock.mockRejectedValue(httpError(500));
  const { page } = inProviders(<MyEventsPanel />);
  render(page);
  const retry = await screen.findByTestId('my-events-retry');
  fetchMock.mockReset();
  return retry;
}

beforeEach(() => {
  fetchMock.mockReset();
  setUser({ pk: VIEWER, username: 'organizer', staff_organization_ids: [7] });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('visibility', () => {
  it('renders nothing for a player without a role', () => {
    setUser({ pk: VIEWER, username: 'player' });
    const { page } = inProviders(<MyEventsPanel />);
    const { container } = render(page);
    expect(container).toBeEmptyDOMElement();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('renders nothing while the first load is running', () => {
    fetchMock.mockReturnValue(deferred().promise);
    const { page } = inProviders(<MyEventsPanel />);
    const { container } = render(page);
    expect(container).toBeEmptyDOMElement();
  });

  it('is the first thing on the home page', async () => {
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    fetchMock.mockResolvedValue(managedEvents());
    const { page } = inProviders(<HomePage />, [
      ['home-stats'],
      {
        tournament_count: 1,
        game_count: 1,
        organization_count: 1,
        league_count: 1,
      },
    ]);
    const { container } = render(page);
    const panel = await screen.findByTestId('my-events-panel');
    expect(container.firstElementChild?.firstElementChild).toBe(panel);
  });

  it('is absent from server HTML', () => {
    useUserStore.setState(useUserStore.getInitialState(), true);
    const { page } = inProviders(<HomePage />, [
      managedEventsKey(VIEWER),
      managedEvents(),
    ]);
    const html = renderToString(page);
    expect(html).toContain('DraftForge');
    expect(html).not.toContain('My events');
  });
});

describe('failed first load', () => {
  it('shows the heading, the message and Retry', async () => {
    const retry = await renderFailed();
    expect(screen.getByRole('heading', { name: 'My events' })).toBeVisible();
    expect(screen.getByText("Couldn't load your events.")).toBeVisible();
    expect(retry).toHaveAccessibleName('Retry');
    expect(retry).not.toHaveAttribute('aria-disabled', 'true');
  });

  it('keeps Retry mounted and focused, and sends one request', async () => {
    const retry = await renderFailed();
    const request = deferred();
    fetchMock.mockReturnValue(request.promise);

    await userEvent.click(retry);
    await waitFor(() => expect(retry).toHaveAttribute('aria-disabled', 'true'));
    expect(retry).toBeEnabled();
    await userEvent.click(retry);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('my-events-retry')).toBe(retry);
    expect(retry).toHaveFocus();
    await act(async () => request.resolve(managedEvents()));
  });

  it('moves focus to the same heading when Retry succeeds', async () => {
    const retry = await renderFailed();
    const heading = screen.getByTestId('my-events-heading');
    fetchMock.mockResolvedValue(managedEvents());

    await userEvent.click(retry);
    await screen.findByTestId('my-events-row-42');

    expect(screen.getByTestId('my-events-heading')).toBe(heading);
    await waitFor(() => expect(heading).toHaveFocus());
  });

  it('keeps focus on Retry when it fails again', async () => {
    const retry = await renderFailed();
    const request = deferred();
    fetchMock.mockReturnValueOnce(request.promise);
    fetchMock.mockRejectedValue(httpError(500));

    await userEvent.click(retry);
    await waitFor(() => expect(retry).toHaveAttribute('aria-disabled', 'true'));
    await act(async () => request.reject(httpError(500)));
    await waitFor(() =>
      expect(retry).not.toHaveAttribute('aria-disabled', 'true'),
    );

    expect(screen.getByTestId('my-events-retry')).toBe(retry);
    expect(retry).toHaveFocus();
  });

  it('does not take focus from elsewhere on a normal load', async () => {
    await renderRows();
    expect(document.body).toHaveFocus();
  });
});

describe('rows', () => {
  it('lists the events in a labelled section', async () => {
    await renderRows({
      events: [managedEvent(), managedEvent({ id: 43, name: 'Winter Cup' })],
    });
    const section = screen.getByRole('region', { name: 'My events' });
    expect(
      within(section).getByRole('heading', { level: 2, name: 'My events' }),
    ).toBeVisible();
    const list = within(section).getByRole('list');
    expect(list.tagName).toBe('UL');
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
  });

  it('shows the event and links its name to the event page', async () => {
    const row = await renderRow();
    const link = within(row).getByRole('link', { name: 'Friday Inhouse' });
    expect(link).toHaveAttribute('href', '/events/42');
    expect(link.querySelector('a, button, [tabindex]')).toBeNull();
    expect(within(row).getByText('Example Org')).toBeVisible();
    expect(within(row).getByText('Signups Open')).toBeVisible();
    expect(within(row).getByText('14 signups / 0 confirmed')).toBeVisible();
    expect(
      within(row).getByText(
        new Date('2027-01-02T01:00:00Z').toLocaleString(undefined, DATE_FORMAT),
      ),
    ).toBeVisible();
  });

  it('uses the singular for one signup', async () => {
    const row = await renderRow({ signup_count: 1 });
    expect(within(row).getByText('1 signup / 0 confirmed')).toBeVisible();
  });
});

describe('cues', () => {
  it('shows signups waiting for approval', async () => {
    const row = await renderRow({ pending_count: 3 });
    const cue = within(row).getByText('3 to approve');
    expect(cue.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });

  it('shows no approval cue at zero', async () => {
    const row = await renderRow({ pending_count: 0 });
    expect(row).not.toHaveTextContent('to approve');
  });

  it.each([
    ['upcoming', 'Past start time'],
    ['signups_open', 'Past start time'],
    ['roll_call', 'Past start time'],
    ['in_progress', 'Past end time'],
  ] as const)('names what an overdue %s event missed', async (state, text) => {
    const row = await renderRow({ state, is_overdue: true });
    const cue = within(row).getByText(text);
    expect(cue.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });

  it('shows no time cue when the event is on time', async () => {
    const row = await renderRow({ is_overdue: false });
    expect(row).not.toHaveTextContent(/Past (start|end) time/);
  });
});

describe('automatic opening', () => {
  const future = new Date(Date.now() + 3 * 86_400_000).toISOString();
  const past = new Date(Date.now() - 60_000).toISOString();

  it('says when an upcoming event opens by itself', async () => {
    const row = await renderRow({ state: 'upcoming', signups_open_at: future });
    const line = within(row).getByText(
      `Signups open automatically ${new Date(future).toLocaleString(undefined, DATE_FORMAT)}`,
    );
    expect(line).toHaveAttribute('id', 'my-events-opening-42');
  });

  it.each([
    ['no opening time', { state: 'upcoming', signups_open_at: null }],
    ['a past opening time', { state: 'upcoming', signups_open_at: past }],
    [
      'signups already open',
      { state: 'signups_open', signups_open_at: future },
    ],
  ] as const)('says nothing with %s', async (_, overrides) => {
    const row = await renderRow(overrides);
    expect(row).not.toHaveTextContent('open automatically');
  });
});

describe('more events', () => {
  const five = [1, 2, 3, 4, 5].map((id) => managedEvent({ id }));

  it('links to the organization events tab', async () => {
    const panel = await renderRows({ events: five, has_more: true });
    expect(panel).toHaveTextContent(
      'Showing the 5 events that need you first.',
    );
    expect(
      screen.getByRole('link', { name: 'See all events' }),
    ).toHaveAttribute('href', '/organizations/7?tab=events');
  });

  it('links to all events when several organizations are involved', async () => {
    await renderRows({
      events: five,
      has_more: true,
      list_organization: null,
    });
    expect(screen.getByTestId('my-events-see-all')).toHaveAttribute(
      'href',
      '/events',
    );
  });

  it('is absent when every event is shown', async () => {
    const panel = await renderRows({ events: five, has_more: false });
    expect(panel).not.toHaveTextContent('need you first');
    expect(screen.queryByTestId('my-events-see-all')).toBeNull();
  });

  it('does not claim there are no events while more are on the way', async () => {
    await renderRows({ events: [], has_more: true });
    expect(screen.queryByTestId('my-events-empty')).toBeNull();
    expect(screen.getByTestId('my-events-see-all')).toBeVisible();
  });
});

describe('no events', () => {
  it('invites organization staff to create one', async () => {
    await renderRows({ events: [] });
    expect(screen.getByTestId('my-events-empty')).toHaveTextContent(
      'No active events. Create one to get started.',
    );
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('tells league staff their leagues have none', async () => {
    await renderRows({ events: [], create_organizations: [] });
    expect(screen.getByTestId('my-events-empty')).toHaveTextContent(
      'No active events in your leagues.',
    );
  });
});
