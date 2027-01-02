import { describe, expect, it } from 'vitest';
import {
  configHasProblems,
  leadChoices,
  leadLabel,
  messagesOffCount,
  messagesSummary,
  messageStatus,
  permissionChecks,
  textProblem,
  unknownPlaceholders,
  visibleOptions,
} from '../notificationRules';
import type { NotificationConfig } from '../schemas';
import {
  CATALOG,
  catalogItem,
  CHANNEL,
  MESSAGE_KEYS,
  messageConfig,
  notificationConfig,
  OTHER_CHANNEL,
  POST_KEYS,
  ROLE,
} from './fixtures';

const at = (config: NotificationConfig, index: number) =>
  messageStatus(config, config.messages![index], CATALOG[index], true);

describe('messageStatus', () => {
  it('says who gets the message', () => {
    const config = notificationConfig();
    expect(CATALOG.map((_, i) => at(config, i))).toEqual([
      'DM to the captain',
      'DM to the captain',
      'DM to the other captain',
      'DM to the other captain',
      'DM to the captain who proposed it',
      'DM to both rosters',
      'DM to the player',
      'DM to the player',
      'DM to both rosters, 24 hours before',
      ...POST_KEYS.map(() => 'Waiting for a channel'),
    ]);
  });

  it('follows the chosen recipients', () => {
    const config = notificationConfig();
    const index = MESSAGE_KEYS.indexOf('season.match_time_changed');
    config.messages![index].recipients = 'captains';
    expect(at(config, index)).toBe('DM to both captains');
  });

  it('lists every lead time of a reminder', () => {
    const config = notificationConfig();
    const index = MESSAGE_KEYS.indexOf('season.match_reminder');
    config.messages![index].recipients = 'captains';
    config.messages![index].lead_minutes = [1440, 60, 15];
    expect(at(config, index)).toBe(
      'DM to both captains, 24 hours, 1 hour and 15 minutes before',
    );
  });

  it('is off when the message or the whole season is off', () => {
    expect(at(notificationConfig({}, ['season.team_approved']), 0)).toBe('Off');
    expect(at(notificationConfig({ enabled: false }), 1)).toBe('Off');
  });
});

describe('channel posts', () => {
  const REMINDER = catalogItem('season.match_reminder');
  const POST = catalogItem('season.round_posted');
  const WAITING = 'DMs are sent. The channel post is waiting for a channel.';

  it.each([
    ['dm', null, 'DM to both rosters, 24 hours before'],
    ['channel', null, 'Waiting for a channel'],
    ['channel', CHANNEL.id, 'Channel post, 24 hours before'],
    ['both', null, WAITING],
    [
      'both',
      CHANNEL.id,
      'DM to both rosters and a channel post, 24 hours before',
    ],
  ] as const)('describes %s with channel %s', (delivery, channel_id, text) => {
    const own = messageConfig(REMINDER.key, { delivery, channel_id });
    expect(messageStatus(notificationConfig(), own, REMINDER, true)).toBe(text);
    const inherited = messageConfig(REMINDER.key, { delivery });
    expect(
      messageStatus(
        notificationConfig({ channel_id }),
        inherited,
        REMINDER,
        true,
      ),
    ).toBe(text);
  });

  it.each([
    ['channel', 'Waiting for a channel'],
    ['both', WAITING],
    ['dm', 'DM to both rosters, 24 hours before'],
  ] as const)(
    'ignores a saved channel without a server: %s',
    (delivery, text) => {
      const config = notificationConfig({ channel_id: CHANNEL.id });
      const own = messageConfig(REMINDER.key, {
        delivery,
        channel_id: OTHER_CHANNEL.id,
      });
      expect(messageStatus(config, own, REMINDER, false)).toBe(text);
      const inherited = messageConfig(REMINDER.key, { delivery });
      expect(messageStatus(config, inherited, REMINDER, false)).toBe(text);
    },
  );

  it('always posts a type that has a channel but no delivery', () => {
    const message = messageConfig(POST.key);
    expect(messageStatus(notificationConfig(), message, POST, true)).toBe(
      'Waiting for a channel',
    );
    expect(
      messageStatus(
        notificationConfig({ channel_id: CHANNEL.id }),
        message,
        POST,
        true,
      ),
    ).toBe('Channel post');
    expect(visibleOptions(message, POST)).toEqual(['channel', 'role', 'text']);
  });

  it('checks the default channel and every post that is on', () => {
    const config = notificationConfig({ channel_id: CHANNEL.id });
    const index = MESSAGE_KEYS.indexOf('season.match_reminder');
    const check = {
      action: 'announcement',
      include_rsvp: false,
      fallback: false,
    };
    const base = {
      ...check,
      key: 'default',
      channel_id: CHANNEL.id,
      role_ids: [],
    };
    expect(permissionChecks(config, CATALOG)).toEqual([base]);
    Object.assign(config.messages![index], {
      delivery: 'both',
      channel_id: OTHER_CHANNEL.id,
      mention_role_id: ROLE.id,
    });
    expect(permissionChecks(config, CATALOG)).toEqual([
      base,
      {
        ...check,
        key: 'season-match_reminder',
        channel_id: OTHER_CHANNEL.id,
        role_ids: [ROLE.id],
      },
    ]);
    config.messages![index].enabled = false;
    expect(permissionChecks(config, CATALOG)).toEqual([base]);
    expect(permissionChecks(notificationConfig(), CATALOG)).toEqual([]);
  });
});

describe('lead times', () => {
  it('reads in the largest units', () => {
    expect([15, 60, 90, 180, 1440, 1500, 2880, 10080].map(leadLabel)).toEqual([
      '15 minutes',
      '1 hour',
      '1 hour 30 minutes',
      '3 hours',
      '24 hours',
      '1 day 1 hour',
      '2 days',
      '7 days',
    ]);
  });

  it('offers the presets and keeps a stored time that is not one', () => {
    expect(leadChoices([1440])).toEqual([1440, 180, 60, 15]);
    expect(leadChoices([2880, 60, 45])).toEqual([2880, 1440, 180, 60, 45, 15]);
  });
});

describe('visibleOptions', () => {
  it('lists the options the message supports', () => {
    const [message] = notificationConfig().messages!;
    expect(visibleOptions(message, CATALOG[0])).toEqual(['text']);
    expect(
      visibleOptions(message, catalogItem(message.key, { options: [] })),
    ).toEqual([]);
  });

  it('hides what the chosen delivery does not use', () => {
    const spec = catalogItem('season.match_reminder');
    const shown = (delivery: 'dm' | 'channel' | 'both') =>
      visibleOptions(messageConfig(spec.key, { delivery }), spec);
    expect(shown('dm')).toEqual([
      'recipients',
      'delivery',
      'lead_minutes',
      'text',
    ]);
    expect(shown('channel')).toEqual([
      'delivery',
      'channel',
      'role',
      'lead_minutes',
      'text',
    ]);
    expect(shown('both')).toEqual(spec.options);
  });
});

describe('custom text', () => {
  it('finds each unknown placeholder once', () => {
    const allowed = ['team', 'season'];
    expect(
      unknownPlaceholders('{team} {nickname} {Team} {nickname} {}', allowed),
    ).toEqual(['nickname', 'Team', '']);
    expect(unknownPlaceholders('{team} in {season}', allowed)).toEqual([]);
  });

  it('refuses what the server refuses', () => {
    expect(textProblem('{team} is in', ['team'])).toBeNull();
    expect(textProblem('{nickname} is in', ['team'])).toBe(
      '{nickname} cannot be used in this message.',
    );
    for (const text of ['{team', 'team}', '{{team}}'])
      expect(textProblem(text, ['team'])).toBe(
        'Curly braces can only be used around a placeholder.',
      );
  });

  it('is a problem even in a message that is off', () => {
    const config = notificationConfig({ enabled: false });
    expect(configHasProblems(config, CATALOG)).toBe(false);
    config.messages![0].custom_text = '{match}';
    expect(configHasProblems(config, CATALOG)).toBe(true);
  });
});

describe('messagesSummary', () => {
  it('counts the types that are off', () => {
    const two = notificationConfig({}, [
      'season.team_approved',
      'season.result_review',
    ]);
    expect(messagesOffCount(two)).toBe(2);
    expect(messagesSummary(two)).toBe('on, 2 types off');
    expect(
      messagesSummary(notificationConfig({}, ['season.team_approved'])),
    ).toBe('on, 1 type off');
    expect(messagesSummary(notificationConfig())).toBe('on');
    expect(messagesSummary({ ...two, enabled: false })).toBe('off');
  });
});
