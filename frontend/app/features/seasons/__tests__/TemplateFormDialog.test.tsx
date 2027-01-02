// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createSeasonTemplate,
  getSeasonDiscordChannels,
  getSeasonNotificationOptions,
  updateSeasonTemplate,
} from '../api';
import { TemplateFormDialog } from '../components/TemplateFormDialog';
import type { SeasonTemplateOut } from '../schemas';
import {
  CHANNEL,
  notificationConfig,
  notificationOptions,
  seasonTemplate,
} from './fixtures';
import { renderWithClient } from './renderWithClient';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({
  createSeasonTemplate: vi.fn(),
  getSeasonDiscordChannels: vi.fn(),
  getSeasonDiscordRoles: vi.fn(),
  getSeasonNotificationOptions: vi.fn(),
  updateSeasonTemplate: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function renderForm(template?: SeasonTemplateOut) {
  const onOpenChange = vi.fn();
  renderWithClient(
    <TemplateFormDialog
      open
      onOpenChange={onOpenChange}
      leagueId={3}
      leagueTimezone="America/New_York"
      template={template}
    />,
  );
  return onOpenChange;
}

function setName(value: string) {
  fireEvent.change(screen.getByTestId('template-form-name'), {
    target: { value },
  });
}
const submit = () =>
  fireEvent.click(screen.getByTestId('template-form-submit'));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(createSeasonTemplate).mockResolvedValue(seasonTemplate(4));
  vi.mocked(getSeasonNotificationOptions).mockResolvedValue(
    notificationOptions(),
  );
  vi.mocked(updateSeasonTemplate).mockResolvedValue(seasonTemplate(4));
  vi.mocked(getSeasonDiscordChannels).mockResolvedValue([CHANNEL]);
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.scrollIntoView ??= () => undefined;
});
afterEach(cleanup);

describe('TemplateFormDialog', () => {
  it('creates a template from the built-in rules in the league timezone', async () => {
    const onOpenChange = renderForm();
    setName('  Main  ');
    fireEvent.click(screen.getByTestId('template-form-default'));
    submit();
    await waitFor(() => expect(createSeasonTemplate).toHaveBeenCalled());
    const [leagueId, body] = vi.mocked(createSeasonTemplate).mock.calls[0];
    expect(leagueId).toBe(3);
    expect(body).toMatchObject({
      name: 'Main',
      is_default: true,
      roster_max: 7,
      tiebreakers: null,
      timezone: 'America/New_York',
    });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it('renames a template without losing its custom tiebreakers', async () => {
    renderForm(seasonTemplate(4));
    setName('Renamed');
    submit();
    await waitFor(() => expect(updateSeasonTemplate).toHaveBeenCalled());
    expect(vi.mocked(updateSeasonTemplate).mock.calls[0]).toEqual([
      3,
      4,
      expect.objectContaining({
        name: 'Renamed',
        tiebreakers: ['coin_flip_seed', 'game_wins'],
      }),
    ]);
  });

  it('requires a name', async () => {
    renderForm();
    setName('   ');
    submit();
    expect(await screen.findByText('Name is required')).toBeInTheDocument();
    expect(createSeasonTemplate).not.toHaveBeenCalled();
  });

  it('applies the season rules to the template', async () => {
    renderForm(seasonTemplate(4));
    fireEvent.change(screen.getByTestId('template-form-roster_min'), {
      target: { value: '12' },
    });
    submit();
    expect(
      await screen.findByText('Roster maximum must be at least the minimum'),
    ).toBeInTheDocument();
  });

  it('shows a taken name on the name field', async () => {
    vi.mocked(createSeasonTemplate).mockRejectedValue({
      response: {
        data: { detail: 'That name is used.', code: 'template_name_taken' },
      },
    });
    const onOpenChange = renderForm();
    setName('Main');
    submit();
    expect(await screen.findByText('That name is used.')).toBeInTheDocument();
    expect(screen.getByTestId('template-form-name')).toHaveAttribute(
      'aria-invalid',
      'true',
    );
    expect(toastError).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it('toasts any other refusal', async () => {
    vi.mocked(createSeasonTemplate).mockRejectedValue({
      response: { data: { detail: 'Too many.', code: 'template_limit' } },
    });
    renderForm();
    setName('Main');
    submit();
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith('Too many. (template_limit)'),
    );
  });
});

describe('Discord messages in the template form', () => {
  const APPROVED = 'notification-season.team_approved';

  it('edits them in a new template, starting from the defaults', async () => {
    renderForm();
    setName('Main');
    fireEvent.click(await screen.findByTestId(`${APPROVED}-enabled`));
    expect(document.querySelectorAll('form form')).toHaveLength(0);
    submit();
    await waitFor(() => expect(createSeasonTemplate).toHaveBeenCalled());
    expect(
      vi.mocked(createSeasonTemplate).mock.calls[0][1].notifications,
    ).toEqual(notificationConfig({}, ['season.team_approved']));
  });

  it('sets the default channel before the template exists', async () => {
    renderForm();
    setName('Main');
    const picker = await screen.findByTestId('notifications-channel');
    await waitFor(() => expect(picker).toBeEnabled());
    fireEvent.pointerDown(picker, {
      button: 0,
      ctrlKey: false,
      pointerType: 'mouse',
    });
    fireEvent.keyDown(
      screen.getByTestId(`notifications-channel-option-${CHANNEL.id}`),
      { key: 'Enter' },
    );
    expect(getSeasonDiscordChannels).toHaveBeenCalledWith(3, false);
    submit();
    await waitFor(() => expect(createSeasonTemplate).toHaveBeenCalled());
    expect(
      vi.mocked(createSeasonTemplate).mock.calls[0][1].notifications,
    ).toEqual(notificationConfig({ channel_id: CHANNEL.id }));
  });

  it('edits them from the stored values of a template', async () => {
    renderForm(
      seasonTemplate(4, {
        notifications: notificationConfig({ enabled: false }),
      }),
    );
    const toggle = await screen.findByTestId('notifications-enabled');
    expect(toggle).not.toBeChecked();
    fireEvent.click(toggle);
    submit();
    await waitFor(() => expect(updateSeasonTemplate).toHaveBeenCalled());
    expect(
      vi.mocked(updateSeasonTemplate).mock.calls[0][2].notifications,
    ).toEqual(notificationConfig());
  });

  it('keeps the stored ones when they were not touched', async () => {
    renderForm(seasonTemplate(4));
    await screen.findByTestId('notifications-enabled');
    submit();
    await waitFor(() => expect(updateSeasonTemplate).toHaveBeenCalled());
    expect(
      vi.mocked(updateSeasonTemplate).mock.calls[0][2].notifications,
    ).toBeNull();
  });

  it('cannot be saved with text the server refuses', async () => {
    renderForm(seasonTemplate(4));
    fireEvent.click(await screen.findByTestId(`${APPROVED}-customize`));
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: 'Hi {nickname}' },
    });
    expect(screen.getByTestId('template-form-submit')).toBeDisabled();
  });

  it('shows a loading state until the options arrive', async () => {
    vi.mocked(getSeasonNotificationOptions).mockReturnValue(
      new Promise(() => {}),
    );
    renderForm();
    expect(
      await screen.findByTestId('template-form-notifications-loading'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('notifications-enabled')).toBeNull();
  });

  it('still saves the rest when the options fail to load', async () => {
    vi.mocked(getSeasonNotificationOptions).mockRejectedValue(
      new Error('boom'),
    );
    renderForm();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load the Discord messages.',
    );
    setName('Main');
    submit();
    await waitFor(() => expect(createSeasonTemplate).toHaveBeenCalled());
    expect(
      vi.mocked(createSeasonTemplate).mock.calls[0][1].notifications,
    ).toBeNull();
  });
});
