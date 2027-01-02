// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  getSeasonNotifications,
  getSeasonTeams,
  saveSeasonAsTemplate,
} from '../api';
import { ManageTab } from '../components/ManageTab';
import { notificationConfig, seasonDetail, seasonTemplate } from './fixtures';
import { renderWithClient } from './renderWithClient';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({
  getSeasonTeams: vi.fn(),
  getSeasonNotifications: vi.fn(),
  saveSeasonAsTemplate: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function openDialog() {
  renderWithClient(<ManageTab season={seasonDetail()} />);
  fireEvent.click(screen.getByTestId('season-save-as-template'));
}

function setName(value: string) {
  fireEvent.change(screen.getByTestId('save-template-name'), {
    target: { value },
  });
}
const submit = () =>
  fireEvent.click(screen.getByTestId('save-template-submit'));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getSeasonTeams).mockResolvedValue([]);
  vi.mocked(getSeasonNotifications).mockResolvedValue({
    config: notificationConfig(),
    problems: [],
  });
  vi.mocked(saveSeasonAsTemplate).mockResolvedValue(seasonTemplate(4));
});
afterEach(cleanup);

describe('SaveAsTemplateDialog', () => {
  it('saves the season from the Manage tab and closes', async () => {
    openDialog();
    setName(' Main ');
    fireEvent.click(screen.getByTestId('save-template-default'));
    submit();
    await waitFor(() =>
      expect(saveSeasonAsTemplate).toHaveBeenCalledWith(7, {
        name: 'Main',
        description: '',
        is_default: true,
        notifications_enabled: true,
      }),
    );
    await waitFor(() =>
      expect(screen.queryByTestId('save-template-dialog')).toBeNull(),
    );
  });

  it('sends the Discord switch when it is turned off', async () => {
    openDialog();
    setName('Quiet');
    const toggle = screen.getByTestId('save-template-notifications');
    expect(toggle).toBeChecked();
    fireEvent.click(toggle);
    submit();
    await waitFor(() =>
      expect(saveSeasonAsTemplate).toHaveBeenCalledWith(7, {
        name: 'Quiet',
        description: '',
        is_default: false,
        notifications_enabled: false,
      }),
    );
  });

  it('says when messages are off in the season', async () => {
    vi.mocked(getSeasonNotifications).mockResolvedValue({
      config: notificationConfig({ enabled: false }),
      problems: [],
    });
    openDialog();
    expect(
      await screen.findByText('They are off in this season.'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('save-template-notifications')).toBeChecked();
  });

  it('does not say so when they are on', async () => {
    openDialog();
    await waitFor(() => expect(getSeasonNotifications).toHaveBeenCalled());
    await Promise.resolve();
    expect(screen.queryByText('They are off in this season.')).toBeNull();
  });

  it('requires a name', async () => {
    openDialog();
    submit();
    expect(await screen.findByText('Name is required')).toBeInTheDocument();
    expect(saveSeasonAsTemplate).not.toHaveBeenCalled();
  });

  it('shows a taken name on the name field', async () => {
    vi.mocked(saveSeasonAsTemplate).mockRejectedValue({
      response: {
        data: { detail: 'That name is used.', code: 'template_name_taken' },
      },
    });
    openDialog();
    setName('Main');
    submit();
    expect(await screen.findByText('That name is used.')).toBeInTheDocument();
    expect(screen.getByTestId('save-template-name')).toHaveAttribute(
      'aria-invalid',
      'true',
    );
    expect(toastError).not.toHaveBeenCalled();
  });
});
