// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  PermissionCheckResult,
  PermissionChecksResponse,
} from '~/features/discord-permissions';
import { postLeagueSeasonPermissionChecks } from '~/features/discord-permissions/api';
import { useUserStore } from '~/store/userStore';
import { getSeasonDiscordChannels, getSeasonDiscordRoles } from '../api';
import { NotificationsEditor } from '../components/NotificationsEditor';
import type {
  NoticeProblem,
  NotificationCatalogItem,
  NotificationConfig,
} from '../schemas';
import {
  CATALOG,
  catalogItem,
  CHANNEL,
  messageConfig,
  noticeProblem,
  notificationConfig,
  OTHER_CHANNEL,
  POST_KEYS,
  ROLE,
} from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('../api', () => ({
  getSeasonDiscordChannels: vi.fn(),
  getSeasonDiscordRoles: vi.fn(),
}));
vi.mock('~/features/discord-permissions/api', () => ({
  postLeagueSeasonPermissionChecks: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.scrollIntoView ??= () => undefined;
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(getSeasonDiscordChannels).mockResolvedValue([
    CHANNEL,
    OTHER_CHANNEL,
  ]);
  vi.mocked(getSeasonDiscordRoles).mockResolvedValue([ROLE]);
  vi.mocked(postLeagueSeasonPermissionChecks).mockImplementation(
    async (_, body) => checked(body.checks.map(({ key }) => key)),
  );
});

function checked(
  keys: string[],
  over: Partial<PermissionCheckResult> = {},
): PermissionChecksResponse {
  return {
    guild_id: '1',
    checks: keys.map((key) => ({
      key,
      action: 'announcement',
      status: 'verified',
      required_all: [],
      required_any: [],
      missing: [],
      granted: [],
      base_granted: [],
      blockers: [],
      destination: {
        kind: 'channel',
        channel_id: CHANNEL.id,
        parent_id: null,
        name: CHANNEL.name,
        channel_type: 0,
        source: 'configured',
      },
      reason: null,
      checked_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      refresh_state: null,
      retry_after_seconds: null,
      ...over,
    })),
  } as PermissionChecksResponse;
}

afterEach(cleanup);

const MUTE = 'Members can mute these';
const APPROVED = 'notification-season.team_approved';
const REJECTED = 'notification-season.team_rejected';

function renderEditor({
  value = notificationConfig(),
  catalog = CATALOG,
  readOnly,
  kind = 'season',
  discordLinked = true,
  problems,
}: {
  value?: NotificationConfig;
  catalog?: NotificationCatalogItem[];
  readOnly?: boolean;
  kind?: 'season' | 'template';
  discordLinked?: boolean;
  problems?: NoticeProblem[];
} = {}) {
  const onChange = vi.fn();
  function Host() {
    const [draft, setDraft] = useState(value);
    return (
      <NotificationsEditor
        value={draft}
        onChange={(next) => {
          onChange(next);
          setDraft(next);
        }}
        catalog={catalog}
        readOnly={readOnly}
        scope={{ leagueId: 3, kind }}
        discordLinked={discordLinked}
        problems={problems}
      />
    );
  }
  renderWithClient(<Host />);
  return onChange;
}

describe('NotificationsEditor', () => {
  it('shows every message under its group, with no form of its own', () => {
    renderEditor();
    expect(
      screen.getByRole('group', { name: 'Captains need to act' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Updates' })).toBeNull();
    expect(screen.getByLabelText('Result reported')).toBeChecked();
    expect(screen.getByTestId(`${APPROVED}-status`)).toHaveTextContent(
      'DM to the captain',
    );
    expect(document.querySelector('form')).toBeNull();
  });

  it('turns one message off and leaves the others', () => {
    const onChange = renderEditor();
    fireEvent.click(screen.getByTestId(`${APPROVED}-enabled`));
    expect(onChange).toHaveBeenCalledWith(
      notificationConfig({}, ['season.team_approved']),
    );
    expect(screen.getByTestId(`${APPROVED}-status`)).toHaveTextContent('Off');
  });

  it('names what the main switch covers', () => {
    const onChange = renderEditor();
    fireEvent.click(
      screen.getByLabelText('Send Discord messages for this season'),
    );
    expect(onChange).toHaveBeenCalledWith(
      notificationConfig({ enabled: false }),
    );
    expect(screen.getByTestId(`${APPROVED}-enabled`)).toBeDisabled();
    cleanup();
    renderEditor({ kind: 'template' });
    expect(
      screen.getByLabelText(
        'Send Discord messages in seasons created from this template',
      ),
    ).toBeChecked();
  });

  it('opens the text of one message', () => {
    const onChange = renderEditor();
    expect(screen.queryByTestId(`${APPROVED}-text`)).toBeNull();
    const customize = screen.getByTestId(`${APPROVED}-customize`);
    expect(customize).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(customize);
    expect(customize).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByTestId(`${REJECTED}-text`)).toBeNull();
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: 'Welcome' },
    });
    const sent = onChange.mock.calls[0][0] as NotificationConfig;
    expect(sent.messages![0].custom_text).toBe('Welcome');
    expect(sent.messages!.slice(1)).toEqual(
      notificationConfig().messages!.slice(1),
    );
  });

  it('never hides text that blocks saving', () => {
    const value = notificationConfig();
    value.messages![0].custom_text = '{nickname}';
    renderEditor({ value });
    fireEvent.click(screen.getByTestId(`${APPROVED}-customize`));
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: '{team}' },
    });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByTestId(`${APPROVED}-text`)).toBeInTheDocument();
  });

  it('offers nothing to customize without options', () => {
    renderEditor({
      catalog: [catalogItem('season.team_approved', { options: [] })],
    });
    expect(screen.queryByTestId(`${APPROVED}-customize`)).toBeNull();
  });

  it('says members can mute on the heading when the whole group is mutable', () => {
    renderEditor({
      catalog: CATALOG.map((item) => ({
        ...item,
        group: 'season_updates' as const,
        mutable: true,
      })),
    });
    expect(screen.getAllByText(MUTE)).toHaveLength(1);
    expect(screen.getByTestId(`${APPROVED}-row`)).not.toHaveTextContent(
      'can mute',
    );
  });

  it('says it on the rows when only some types are mutable', () => {
    renderEditor({
      catalog: [
        catalogItem('season.team_approved', { mutable: true }),
        catalogItem('season.team_rejected'),
      ],
    });
    expect(screen.queryByText(MUTE)).toBeNull();
    expect(screen.getByTestId(`${APPROVED}-row`)).toHaveTextContent(
      'Members can mute this',
    );
    expect(screen.getByTestId(`${REJECTED}-row`)).not.toHaveTextContent(
      'can mute',
    );
  });

  it('says nothing when no type is mutable', () => {
    renderEditor();
    expect(screen.queryByText(/can mute/)).toBeNull();
  });

  it('shows the text but changes nothing when read-only', () => {
    renderEditor({ readOnly: true });
    expect(screen.getByTestId('notifications-enabled')).toBeDisabled();
    expect(screen.getByTestId(`${APPROVED}-enabled`)).toBeDisabled();
    fireEvent.click(screen.getByTestId(`${APPROVED}-customize`));
    expect(screen.getByTestId(`${APPROVED}-text`)).toBeDisabled();
  });
});

describe('channel options', () => {
  const REMINDER = 'notification-season.match_reminder';
  const WAITING = 'DMs are sent. The channel post is waiting for a channel.';
  const reminder = (over: Parameters<typeof messageConfig>[1]) => {
    const config = notificationConfig();
    config.messages = config.messages!.map((m) =>
      m.key === 'season.match_reminder' ? { ...m, ...over } : m,
    );
    return config;
  };
  const customize = () =>
    fireEvent.click(screen.getByTestId(`${REMINDER}-customize`));
  const status = () => screen.getByTestId(`${REMINDER}-status`);
  const lastReminder = (onChange: ReturnType<typeof vi.fn>) =>
    (onChange.mock.lastCall![0] as NotificationConfig).messages!.find(
      (m) => m.key === 'season.match_reminder',
    );

  async function pickChannel(testId: string, id: string) {
    await waitFor(() => expect(screen.getByTestId(testId)).toBeEnabled());
    fireEvent.pointerDown(screen.getByTestId(testId), {
      button: 0,
      ctrlKey: false,
      pointerType: 'mouse',
    });
    fireEvent.keyDown(screen.getByTestId(`${testId}-option-${id}`), {
      key: 'Enter',
    });
  }

  it('shows only what the delivery uses, and restores hidden values', async () => {
    const onChange = renderEditor({
      value: reminder({
        delivery: 'both',
        recipients: 'captains',
        channel_id: CHANNEL.id,
        mention_role_id: ROLE.id,
      }),
    });
    customize();
    const shown = () =>
      ['recipients-captains', 'channel', 'role'].map(
        (part) => screen.queryByTestId(`${REMINDER}-${part}`) !== null,
      );
    expect(shown()).toEqual([true, true, true]);
    fireEvent.click(screen.getByTestId(`${REMINDER}-delivery-dm`));
    expect(shown()).toEqual([true, false, false]);
    fireEvent.click(screen.getByTestId(`${REMINDER}-delivery-channel`));
    expect(shown()).toEqual([false, true, true]);
    fireEvent.click(screen.getByTestId(`${REMINDER}-delivery-both`));
    expect(screen.getByTestId(`${REMINDER}-recipients-captains`)).toBeChecked();
    await waitFor(() => {
      expect(screen.getByTestId(`${REMINDER}-channel`)).toHaveTextContent(
        CHANNEL.name,
      );
      expect(screen.getByTestId(`${REMINDER}-role`)).toHaveTextContent(
        ROLE.name,
      );
    });
    expect(lastReminder(onChange)).toEqual(
      messageConfig('season.match_reminder', {
        delivery: 'both',
        recipients: 'captains',
        channel_id: CHANNEL.id,
        mention_role_id: ROLE.id,
      }),
    );
  });

  it('says what waits for a channel until the default is picked', async () => {
    const onChange = renderEditor({ value: reminder({ delivery: 'both' }) });
    expect(status()).toHaveTextContent(WAITING);
    await pickChannel('notifications-channel', CHANNEL.id);
    expect(onChange).toHaveBeenCalledWith({
      ...reminder({ delivery: 'both' }),
      channel_id: CHANNEL.id,
    });
    expect(status()).not.toHaveTextContent('waiting');
    fireEvent.click(screen.getByTestId('notifications-channel-clear'));
    expect(onChange.mock.lastCall![0].channel_id).toBeNull();
  });

  it('picks a channel and a role for one message', async () => {
    const onChange = renderEditor({
      value: { ...reminder({ delivery: 'channel' }), channel_id: CHANNEL.id },
    });
    customize();
    await waitFor(() =>
      expect(screen.getByTestId(`${REMINDER}-channel`)).toHaveTextContent(
        'Season default (#league-news)',
      ),
    );
    await pickChannel(`${REMINDER}-channel`, OTHER_CHANNEL.id);
    expect(lastReminder(onChange)?.channel_id).toBe(OTHER_CHANNEL.id);
    fireEvent.click(screen.getByTestId(`${REMINDER}-role`));
    fireEvent.click(screen.getByRole('button', { name: /^@Players/ }));
    expect(lastReminder(onChange)?.mention_role_id).toBe(ROLE.id);
    fireEvent.click(screen.getByTestId(`${REMINDER}-role-clear`));
    expect(lastReminder(onChange)?.mention_role_id).toBeNull();
  });

  it('lists the season posts with a channel, a role and text only', () => {
    renderEditor({ catalog: POST_KEYS.map((key) => catalogItem(key)) });
    expect(screen.getByText('Channel posts')).toBeInTheDocument();
    for (const key of POST_KEYS) {
      const id = `notification-${key}`;
      expect(screen.getByTestId(`${id}-status`)).toHaveTextContent(
        'Waiting for a channel',
      );
      fireEvent.click(screen.getByTestId(`${id}-customize`));
      for (const part of ['channel', 'role', 'text'])
        expect(screen.getByTestId(`${id}-${part}`)).toBeInTheDocument();
    }
    expect(screen.queryByText('Send as')).toBeNull();
    expect(screen.queryByText('Send to')).toBeNull();
  });

  it('has no channel controls when nothing can be posted', () => {
    renderEditor({ catalog: [catalogItem('season.team_approved')] });
    expect(screen.queryByTestId('notifications-channel')).toBeNull();
    expect(getSeasonDiscordChannels).not.toHaveBeenCalled();
  });

  it('loads the channels once for twelve pickers and refreshes them all', async () => {
    const post = messageConfig('season.team_approved');
    const keys = Array.from({ length: 11 }, (_, i) => `season.post_${i}`);
    renderEditor({
      value: notificationConfig({
        messages: keys.map((key) => ({ ...post, key: key as typeof post.key })),
      }),
      catalog: keys.map((key) => ({
        ...catalogItem('season.team_approved', {
          options: ['channel', 'text'],
        }),
        key: key as typeof post.key,
      })),
    });
    for (const button of screen.getAllByText('Customize'))
      fireEvent.click(button);
    const pickers = () => screen.getAllByTitle('Refresh channels');
    await waitFor(() => {
      expect(pickers()).toHaveLength(12);
      for (const button of pickers()) expect(button).toBeEnabled();
    });
    expect(getSeasonDiscordChannels).toHaveBeenCalledTimes(1);

    const added = { ...CHANNEL, id: '44444444444444444', name: 'new' };
    vi.mocked(getSeasonDiscordChannels).mockResolvedValue([added]);
    fireEvent.click(pickers()[0]);
    const last = `notification-${keys[10]}-channel`;
    await waitFor(() =>
      expect(getSeasonDiscordChannels).toHaveBeenLastCalledWith(3, true),
    );
    await pickChannel(last, added.id);
    expect(screen.getByTestId(last)).toHaveTextContent('new');
    expect(getSeasonDiscordChannels).toHaveBeenCalledTimes(2);
  });

  it('explains a missing server and keeps the DM options', () => {
    const onChange = renderEditor({
      value: reminder({ delivery: 'both' }),
      discordLinked: false,
    });
    expect(screen.getByTestId('notifications-unlinked')).toHaveTextContent(
      'no Discord server',
    );
    expect(screen.queryByTestId('notifications-channel')).toBeNull();
    customize();
    expect(screen.queryByTestId(`${REMINDER}-channel`)).toBeNull();
    expect(screen.queryByTestId(`${REMINDER}-role`)).toBeNull();
    expect(screen.getByTestId(`${REMINDER}-delivery-channel`)).toBeDisabled();
    fireEvent.click(screen.getByTestId(`${REMINDER}-delivery-dm`));
    expect(lastReminder(onChange)?.delivery).toBe('dm');
    fireEvent.click(screen.getByTestId(`${REMINDER}-recipients-captains`));
    expect(lastReminder(onChange)?.recipients).toBe('captains');
    expect(getSeasonDiscordChannels).not.toHaveBeenCalled();
    expect(postLeagueSeasonPermissionChecks).not.toHaveBeenCalled();
  });

  it('claims no post without a server and clears what was saved', () => {
    const value = {
      ...reminder({
        delivery: 'both',
        channel_id: OTHER_CHANNEL.id,
        mention_role_id: ROLE.id,
      }),
      channel_id: CHANNEL.id,
    };
    const onChange = renderEditor({ value, discordLinked: false });
    expect(status()).toHaveTextContent(WAITING);
    fireEvent.click(
      screen.getByRole('button', { name: 'Clear saved channels and roles' }),
    );
    expect(onChange).toHaveBeenCalledWith(reminder({ delivery: 'both' }));
    expect(screen.queryByTestId('notifications-clear-saved')).toBeNull();
  });

  it('offers to clear only what is saved, hidden and editable', () => {
    const shown = () => screen.queryByTestId('notifications-clear-saved');
    const value = notificationConfig({ channel_id: CHANNEL.id });
    renderEditor({ discordLinked: false });
    expect(shown()).toBeNull();
    cleanup();
    renderEditor({ value });
    expect(shown()).toBeNull();
    cleanup();
    renderEditor({ value, discordLinked: false, readOnly: true });
    expect(shown()).toBeNull();
    cleanup();
    renderEditor({
      value: reminder({ mention_role_id: ROLE.id }),
      discordLinked: false,
    });
    expect(shown()).toBeInTheDocument();
  });

  it('warns when the bot cannot post in the channel', async () => {
    vi.mocked(postLeagueSeasonPermissionChecks).mockImplementation(
      async (_, body) => ({
        guild_id: '1',
        checks: body.checks.flatMap(
          ({ key }) =>
            checked(
              [key],
              key === 'default'
                ? {}
                : {
                    status: 'missing_permissions',
                    missing: ['SEND_MESSAGES'],
                  },
            ).checks,
        ),
      }),
    );
    renderEditor({
      value: {
        ...reminder({ delivery: 'both', channel_id: OTHER_CHANNEL.id }),
        channel_id: CHANNEL.id,
      },
    });
    await waitFor(() =>
      expect(screen.getByTestId(`${REMINDER}-check`)).toHaveTextContent(
        'Missing permissions',
      ),
    );
    expect(screen.getByTestId(`${REMINDER}-check`)).toHaveTextContent(
      'The bot may not be able to post here.',
    );
    expect(screen.getByTestId('notifications-channel-check')).toHaveTextContent(
      'Permissions verified',
    );
    expect(
      screen.getByTestId('notifications-channel-check'),
    ).not.toHaveTextContent('may not');
    expect(postLeagueSeasonPermissionChecks).toHaveBeenCalledWith(
      3,
      expect.objectContaining({ refresh: false }),
      expect.anything(),
    );
  });

  it('checks nothing when read-only', async () => {
    renderEditor({
      value: notificationConfig({ channel_id: CHANNEL.id }),
      readOnly: true,
    });
    await waitFor(() =>
      expect(screen.getByTestId('notifications-channel')).toHaveTextContent(
        CHANNEL.name,
      ),
    );
    expect(screen.getByTestId('notifications-channel')).toBeDisabled();
    expect(screen.queryByTestId('notifications-channel-check')).toBeNull();
    expect(postLeagueSeasonPermissionChecks).not.toHaveBeenCalled();
  });

  it('lists recent posts that failed or may have failed', () => {
    renderEditor({
      problems: [
        noticeProblem(),
        noticeProblem({ reason: 'uncertain', at: '2026-10-02T18:00:00Z' }),
      ],
    });
    const items = screen
      .getByTestId('notifications-problems')
      .querySelectorAll('li');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent(/Match reminder.*was not posted/);
    expect(items[1]).toHaveTextContent(
      /Match reminder.*may not have been posted/,
    );
  });

  it('shows no problems when there are none', () => {
    renderEditor({ problems: [] });
    expect(screen.queryByTestId('notifications-problems')).toBeNull();
  });
});
