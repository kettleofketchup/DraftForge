// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  getSeasonNotificationOptions,
  getSeasonNotifications,
  getSeasonTeams,
  updateSeasonNotifications,
} from '../api';
import { ManageTab } from '../components/ManageTab';
import type { SeasonStatus } from '../schemas';
import {
  noticeProblem,
  notificationConfig,
  notificationOptions,
  seasonDetail,
} from './fixtures';
import { renderWithClient } from './renderWithClient';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({
  getSeasonTeams: vi.fn(),
  getSeasonNotificationOptions: vi.fn(),
  getSeasonNotifications: vi.fn(),
  updateSeasonNotifications: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

const APPROVED = 'notification-season.team_approved';
const save = () => screen.getByTestId('season-notifications-save');

function openDialog(status: SeasonStatus = 'regular_season') {
  renderWithClient(<ManageTab season={seasonDetail({ status })} />);
  fireEvent.click(screen.getByTestId('season-notifications-open'));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getSeasonTeams).mockResolvedValue([]);
  vi.mocked(getSeasonNotificationOptions).mockResolvedValue(
    notificationOptions(),
  );
  vi.mocked(getSeasonNotifications).mockResolvedValue({
    config: notificationConfig(),
    problems: [],
  });
  vi.mocked(updateSeasonNotifications).mockResolvedValue(notificationConfig());
});
afterEach(cleanup);

describe('SeasonNotificationsDialog', () => {
  it('saves the edited config and closes', async () => {
    openDialog();
    fireEvent.click(await screen.findByTestId(`${APPROVED}-enabled`));
    expect(document.querySelectorAll('form form')).toHaveLength(0);
    fireEvent.click(save());
    await waitFor(() =>
      expect(updateSeasonNotifications).toHaveBeenCalledWith(
        7,
        notificationConfig({}, ['season.team_approved']),
      ),
    );
    await waitFor(() =>
      expect(screen.queryByTestId('season-notifications-dialog')).toBeNull(),
    );
  });

  it('cannot be saved with an unknown placeholder', async () => {
    openDialog();
    fireEvent.click(await screen.findByTestId(`${APPROVED}-customize`));
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: 'Hi {nickname}' },
    });
    expect(screen.getByRole('alert')).toHaveTextContent('{nickname}');
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: 'Hi {team}' },
    });
    expect(save()).toBeEnabled();
  });

  it('keeps the draft when the server refuses it', async () => {
    vi.mocked(updateSeasonNotifications).mockRejectedValue({
      response: { data: { detail: 'Finished.', code: 'season_frozen' } },
    });
    openDialog();
    fireEvent.click(await screen.findByTestId(`${APPROVED}-enabled`));
    fireEvent.click(save());
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith('Finished. (season_frozen)'),
    );
    expect(screen.getByTestId(`${APPROVED}-enabled`)).not.toBeChecked();
  });

  it.each([
    [
      400,
      'unknown_role',
      'Choose a role that Discord allows anyone to mention.',
    ],
    [503, 'discord_unavailable', 'Discord did not respond. Try again shortly.'],
  ])('explains a %s %s', async (status, code, detail) => {
    vi.mocked(updateSeasonNotifications).mockRejectedValue({
      response: { status, data: { detail, code } },
    });
    openDialog();
    fireEvent.click(await screen.findByTestId(`${APPROVED}-enabled`));
    fireEvent.click(save());
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith(`${detail} (${code})`),
    );
  });

  it('shows recent failed posts and the missing server', async () => {
    vi.mocked(getSeasonNotificationOptions).mockResolvedValue(
      notificationOptions({ discord_linked: false }),
    );
    vi.mocked(getSeasonNotifications).mockResolvedValue({
      config: notificationConfig(),
      problems: [noticeProblem()],
    });
    openDialog();
    expect(
      await screen.findByTestId('notifications-problems'),
    ).toHaveTextContent('Match reminder');
    expect(screen.getByTestId('notifications-unlinked')).toBeInTheDocument();
  });

  it.each(['completed', 'cancelled'] as const)(
    'is read-only for a %s season',
    async (status) => {
      openDialog(status);
      expect(await screen.findByTestId('notifications-enabled')).toBeDisabled();
      expect(screen.queryByTestId('season-notifications-save')).toBeNull();
      expect(
        screen.getByText(
          'This season has finished, so these can no longer be changed.',
        ),
      ).toBeInTheDocument();
    },
  );

  it('cannot be saved before it has loaded', async () => {
    vi.mocked(getSeasonNotifications).mockRejectedValue(new Error('boom'));
    openDialog();
    expect(save()).toBeDisabled();
    expect(
      await screen.findByText('Could not load the Discord messages.'),
    ).toHaveAttribute('role', 'alert');
    expect(save()).toBeDisabled();
  });
});
