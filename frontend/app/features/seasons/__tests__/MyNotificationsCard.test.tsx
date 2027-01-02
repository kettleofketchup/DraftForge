// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import {
  getMySeasonNotifications,
  getSeasonTeams,
  updateMySeasonNotifications,
} from '../api';
import { SeasonOverviewTab } from '../components/SeasonOverviewTab';
import { seasonKeys } from '../queryKeys';
import type { MyNotificationsOut } from '../schemas';
import { seasonDetail } from './fixtures';
import { renderWithClient } from './renderWithClient';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({
  getMySeasonNotifications: vi.fn(),
  getSeasonTeams: vi.fn(),
  updateMySeasonNotifications: vi.fn(),
}));

const state = (over: Partial<MyNotificationsOut> = {}): MyNotificationsOut => ({
  updates_muted: false,
  can_mute: true,
  always_sent: ['Team approved', 'Result reported'],
  ...over,
});
const renderTab = () =>
  renderWithClient(<SeasonOverviewTab season={seasonDetail({ pk: 7 })} />);
const toggle = () => screen.findByTestId('my-notifications-toggle');

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getSeasonTeams).mockResolvedValue([]);
  vi.mocked(getMySeasonNotifications).mockResolvedValue(state());
  useUserStore.setState({ currentUser: { pk: 5 } as never });
});
afterEach(cleanup);

describe('MyNotificationsCard', () => {
  it('says what is covered and what is always sent', async () => {
    renderTab();
    expect(await toggle()).toBeChecked();
    expect(
      screen.getByRole('switch', {
        name: 'Rosters, match time changes and match reminders',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Discord messages from this organization's seasons"),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Always sent: Team approved, Result reported.'),
    ).toBeInTheDocument();
  });

  it('leaves out the second line when everything can be muted', async () => {
    vi.mocked(getMySeasonNotifications).mockResolvedValue(
      state({ always_sent: [] }),
    );
    renderTab();
    await toggle();
    expect(screen.queryByText(/Always sent/)).toBeNull();
  });

  it('is hidden and not requested when signed out', () => {
    useUserStore.setState({ currentUser: null as never });
    renderTab();
    expect(screen.getByTestId('season-overview')).toBeInTheDocument();
    expect(screen.queryByTestId('my-notifications')).toBeNull();
    expect(getMySeasonNotifications).not.toHaveBeenCalled();
  });

  it.each([
    ['nothing can be muted', state({ can_mute: false })],
    ['the league has no organization', null],
  ])('is hidden when %s', async (_, data) => {
    vi.mocked(getMySeasonNotifications).mockResolvedValue(data);
    const { client } = renderTab();
    await waitFor(() =>
      expect(
        client.getQueryState(seasonKeys.myNotifications(5, 7))?.status,
      ).toBe('success'),
    );
    expect(screen.queryByTestId('my-notifications')).toBeNull();
  });

  it.each([true, false])(
    'sends updates_muted %s and shows the result',
    async (muted) => {
      vi.mocked(getMySeasonNotifications).mockResolvedValueOnce(
        state({ updates_muted: !muted }),
      );
      vi.mocked(getMySeasonNotifications).mockResolvedValue(
        state({ updates_muted: muted }),
      );
      vi.mocked(updateMySeasonNotifications).mockResolvedValue(
        state({ updates_muted: muted }),
      );
      const { client } = renderTab();
      const other = seasonKeys.myNotifications(5, 8);
      client.setQueryData(other, state());
      fireEvent.click(await toggle());
      await waitFor(() =>
        expect(updateMySeasonNotifications).toHaveBeenCalledWith(7, {
          updates_muted: muted,
        }),
      );
      await waitFor(async () =>
        expect(await toggle()).toHaveAttribute('aria-checked', String(!muted)),
      );
      // The mute covers the organization's other seasons too.
      await waitFor(() =>
        expect(client.getQueryState(other)?.isInvalidated).toBe(true),
      );
    },
  );

  it('shows the new value while saving, and the old one after a failure', async () => {
    let fail: (err: Error) => void = () => {};
    vi.mocked(updateMySeasonNotifications).mockReturnValue(
      new Promise((_, reject) => {
        fail = reject;
      }),
    );
    renderTab();
    fireEvent.click(await toggle());
    await waitFor(async () => expect(await toggle()).not.toBeChecked());
    expect(await toggle()).toBeDisabled();
    await act(async () => fail(new Error('boom')));
    await waitFor(async () => expect(await toggle()).toBeChecked());
    expect(toastError).toHaveBeenCalledWith(
      'Could not save your Discord message choice',
    );
  });
});
